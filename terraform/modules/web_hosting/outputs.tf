output "web_bucket_id" {
  description = "Private S3 bucket name hosting static Astro build files"
  value       = aws_s3_bucket.web.id
}

output "web_bucket_arn" {
  description = "Private S3 bucket ARN hosting static Astro build files"
  value       = aws_s3_bucket.web.arn
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID for cache invalidation in CD"
  value       = aws_cloudfront_distribution.web.id
}

output "cloudfront_domain_name" {
  description = "CloudFront distribution domain name"
  value       = aws_cloudfront_distribution.web.domain_name
}

output "cloudfront_url" {
  description = "Public HTTPS URL of the deployed Astro web app"
  value       = "https://${aws_cloudfront_distribution.web.domain_name}"
}

output "github_deploy_role_arn" {
  description = "IAM Role ARN assumed via OIDC by GitHub Actions in the Astro repository"
  value       = aws_iam_role.github_deploy.arn
}
