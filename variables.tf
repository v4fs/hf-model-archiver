variable "region" {
  description = "AWS region for the instance and the archive bucket."
  type        = string
  default     = "us-east-1"
}

variable "aws_account_id" {
  description = "If set, Terraform refuses to run against any other AWS account (guards against wrong credentials). ./archive sets it on first run."
  type        = string
  default     = null
}

variable "name" {
  description = "Name prefix for all resources."
  type        = string
  default     = "hf-archive"
}

variable "create_instance" {
  description = "Set to false (and apply) to remove the EC2 instance once archiving is done. The bucket is kept."
  type        = bool
  default     = true
}

variable "instance_type" {
  description = "EC2 instance type (x86_64). The job is network-bound: t3.small is cheapest per hour, c6in.large is much faster for big models. ./archive offers both."
  type        = string
  default     = "t3.small"
}

variable "availability_zone" {
  description = "Availability zone for the instance (its default subnet is used). Must offer instance_type. Null = any default subnet. ./archive picks one."
  type        = string
  default     = null
}

variable "root_volume_throughput" {
  description = "gp3 disk throughput in MB/s (125-750). 125 is included in the disk price; more costs extra but speeds up big jobs."
  type        = number
  default     = 125

  validation {
    condition     = var.root_volume_throughput >= 125 && var.root_volume_throughput <= 750
    error_message = "root_volume_throughput must be between 125 and 750 MB/s."
  }
}

variable "root_volume_gb" {
  description = "Root EBS volume size in GB. Must fit the largest single model (models are processed one at a time and deleted locally after upload)."
  type        = number
  default     = 100
}

variable "hf_token_ssm_parameter" {
  description = "Name of an SSM SecureString parameter holding your Hugging Face token. Create it yourself (see README); Terraform never sees the token."
  type        = string
  default     = "/hf-archive/hf_token"
}

variable "storage_class" {
  description = "S3 storage class for archived weights: GLACIER (Flexible Retrieval), DEEP_ARCHIVE (cheapest, 12-48h restore), GLACIER_IR (instant retrieval) or STANDARD (regular S3, no Glacier)."
  type        = string
  default     = "GLACIER"

  validation {
    condition     = contains(["GLACIER", "DEEP_ARCHIVE", "GLACIER_IR", "STANDARD"], var.storage_class)
    error_message = "storage_class must be GLACIER, DEEP_ARCHIVE, GLACIER_IR or STANDARD."
  }
}

variable "hf_models" {
  description = <<-EOT
    Models to archive. Each entry:
      repo_id        - e.g. "mistralai/Mistral-7B-Instruct-v0.3"
      revision       - branch, tag or commit (default "main"); the resolved commit SHA is used as the S3 prefix
      allow_patterns - optional glob list to download only some files (e.g. only *.safetensors + configs)
  EOT
  type = list(object({
    repo_id        = string
    revision       = optional(string, "main")
    allow_patterns = optional(list(string))
  }))
  default = []
}

variable "shutdown_when_done" {
  description = "Stop the instance automatically after the archive job finishes (it stops, not terminates, so logs stay inspectable)."
  type        = bool
  default     = true
}

variable "run_id" {
  description = "Identifies one archive run. The job log goes to s3://<bucket>/_logs/<run_id>.log; a new value gives a fresh instance. Set by ./archive."
  type        = string
  default     = "manual"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+$", var.run_id))
    error_message = "run_id may only contain letters, digits, '.', '_' and '-'."
  }
}
