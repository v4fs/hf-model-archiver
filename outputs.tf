output "bucket" {
  description = "S3 bucket holding the archived weights."
  value       = aws_s3_bucket.archive.id
}

output "instance_id" {
  value = try(aws_instance.archiver[0].id, null)
}

output "connect" {
  description = "Open a shell on the instance (needs the Session Manager plugin locally)."
  value       = try("aws ssm start-session --region ${var.region} --target ${aws_instance.archiver[0].id}", null)
}

output "follow_logs" {
  description = "Run this inside the SSM session to watch progress."
  value       = "sudo journalctl -u hf-archive -f"
}

output "list_archive" {
  value = "aws s3 ls --region ${var.region} --recursive s3://${aws_s3_bucket.archive.id}/ | grep _manifest.json"
}

output "region" {
  value = var.region
}
