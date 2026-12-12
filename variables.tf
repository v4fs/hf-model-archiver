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

variable "hf_token_ssm_parameter" {
  description = "Name of an SSM SecureString parameter holding your Hugging Face token. Create it yourself (see README); Terraform never sees the token."
  type        = string
  default     = "/hf-archive/hf_token"
}

variable "shutdown_when_done" {
  description = "Stop the instance automatically after the archive job finishes (it stops, not terminates, so logs stay inspectable)."
  type        = bool
  default     = true
}

variable "jobs" {
  description = <<-EOT
    Archive jobs, keyed by run id (letters, digits, '.', '_', '-'). Each job gets its own temporary
    instance; remove a job from the map (and apply) to remove its instance. ./archive manages this.
      models                 - list of { repo_id, revision (default "main"), allow_patterns (optional globs) }
      storage_class          - GLACIER, DEEP_ARCHIVE, GLACIER_IR or STANDARD
      instance_type          - x86_64 type; t3.small is cheapest per hour, c6in.large much faster
      availability_zone      - zone whose default subnet to use (must offer instance_type); null = any
      root_volume_gb         - must fit the job's largest model (models run one at a time)
      root_volume_throughput - gp3 MB/s, 125-750; above 125 costs extra
    The job log goes to s3://<bucket>/_logs/<run id>.log, the per-model result to <run id>.result.json.
  EOT
  type = map(object({
    models = list(object({
      repo_id        = string
      revision       = optional(string, "main")
      allow_patterns = optional(list(string))
    }))
    storage_class          = optional(string, "GLACIER")
    instance_type          = optional(string, "t3.small")
    availability_zone      = optional(string)
    root_volume_gb         = optional(number, 100)
    root_volume_throughput = optional(number, 125)
  }))
  default = {}

  validation {
    condition     = alltrue([for id, job in var.jobs : can(regex("^[A-Za-z0-9_.-]+$", id)) && length(job.models) > 0])
    error_message = "Job ids may only contain letters, digits, '.', '_' and '-', and every job needs at least one model."
  }
  validation {
    condition     = alltrue([for job in values(var.jobs) : contains(["GLACIER", "DEEP_ARCHIVE", "GLACIER_IR", "STANDARD"], job.storage_class)])
    error_message = "storage_class must be GLACIER, DEEP_ARCHIVE, GLACIER_IR or STANDARD."
  }
  validation {
    condition     = alltrue([for job in values(var.jobs) : job.root_volume_throughput >= 125 && job.root_volume_throughput <= 750])
    error_message = "root_volume_throughput must be between 125 and 750 MB/s."
  }
}
