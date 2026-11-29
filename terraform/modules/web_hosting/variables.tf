variable "project_name" {
  description = "Project identifier used in naming and tagging"
  type        = string
}

variable "environment" {
  description = "Environment identifier (e.g. dev)"
  type        = string
}

variable "github_repository" {
  description = "GitHub repository (owner/repo) allowed to deploy static assets via OIDC"
  type        = string
  default     = "jeancdevx/american-tower-web"
}

variable "github_branches" {
  description = "Branches in github_repository allowed to assume the GitHub Actions deploy role"
  type        = list(string)
  default     = ["main", "develop"]
}

variable "price_class" {
  description = "CloudFront price class (PriceClass_100 covers Americas and Europe)"
  type        = string
  default     = "PriceClass_100"
}

variable "force_destroy" {
  description = "Allow destroying the static web S3 bucket even when non-empty"
  type        = bool
  default     = true
}
