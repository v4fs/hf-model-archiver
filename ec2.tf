data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

data "aws_ssm_parameter" "al2023_ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
  dynamic "filter" {
    for_each = var.availability_zone == null ? [] : [var.availability_zone]
    content {
      name   = "availability-zone"
      values = [filter.value]
    }
  }
}

# ---------------------------------------------------------------- IAM

resource "aws_iam_role" "archiver" {
  name_prefix = "${var.name}-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Shell access via SSM Session Manager (no SSH key, no open ports).
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.archiver.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "archiver" {
  name = "archive-access"
  role = aws_iam_role.archiver.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadHfToken"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:${data.aws_partition.current.partition}:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/${trimprefix(var.hf_token_ssm_parameter, "/")}"
      },
      {
        Sid      = "ListBucket"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.archive.arn
      },
      {
        Sid      = "WriteObjects"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
        Resource = "${aws_s3_bucket.archive.arn}/*"
      },
    ]
  })
}

resource "aws_iam_instance_profile" "archiver" {
  name_prefix = "${var.name}-"
  role        = aws_iam_role.archiver.name
}

# ---------------------------------------------------------------- Network

resource "aws_security_group" "archiver" {
  name_prefix = "${var.name}-"
  description = "HF archiver: egress only, no inbound"
  vpc_id      = data.aws_vpc.default.id

  egress {
    description = "All outbound (Hugging Face, S3, SSM)"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# ---------------------------------------------------------------- Instance

locals {
  user_data = templatefile("${path.module}/scripts/user_data.sh.tftpl", {
    region             = var.region
    bucket             = aws_s3_bucket.archive.id
    log_key            = "_logs/${var.run_id}.log"
    hf_token_param     = var.hf_token_ssm_parameter
    shutdown_when_done = var.shutdown_when_done
    archive_py         = file("${path.module}/scripts/archive.py")
    config_json = jsonencode({
      bucket        = aws_s3_bucket.archive.id
      result_key    = "_logs/${var.run_id}.result.json"
      region        = var.region
      storage_class = var.storage_class
      models        = var.hf_models
    })
  })
}

resource "aws_instance" "archiver" {
  count = var.create_instance ? 1 : 0

  ami                                  = data.aws_ssm_parameter.al2023_ami.value
  instance_type                        = var.instance_type
  subnet_id                            = data.aws_subnets.default.ids[0]
  vpc_security_group_ids               = [aws_security_group.archiver.id]
  iam_instance_profile                 = aws_iam_instance_profile.archiver.name
  associate_public_ip_address          = true # default VPC has no NAT; needed for outbound internet
  instance_initiated_shutdown_behavior = "stop"

  # Gzipped (cloud-init unpacks it) to stay well under EC2's 16 KB user-data limit.
  user_data_base64            = base64gzip(local.user_data)
  user_data_replace_on_change = true # changing hf_models or run_id re-creates the instance and re-runs the job

  metadata_options {
    http_tokens   = "required" # IMDSv2 only
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_gb
    throughput            = var.root_volume_throughput
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name  = var.name
    RunId = var.run_id
  }

  lifecycle {
    ignore_changes = [ami] # don't replace the box just because a newer AL2023 AMI was published

    precondition {
      condition     = length(var.hf_models) > 0
      error_message = "hf_models is empty: list at least one model (or run ./archive)."
    }
  }

  depends_on = [aws_iam_role_policy.archiver, aws_iam_role_policy_attachment.ssm_core]
}
