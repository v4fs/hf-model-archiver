output "bucket" {
  description = "S3 bucket holding the archived weights."
  value       = aws_s3_bucket.archive.id
}

output "jobs" {
  description = "The jobs as last applied. ./archive reads them from here (the state in S3), not from local files."
  value       = var.jobs
}

output "instances" {
  description = "Instance id of each job."
  value       = { for id, instance in aws_instance.archiver : id => instance.id }
}

output "connect" {
  description = "Open a shell on a job's instance (needs the Session Manager plugin locally)."
  value       = { for id, instance in aws_instance.archiver : id => "aws ssm start-session --region ${var.region} --target ${instance.id}" }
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
