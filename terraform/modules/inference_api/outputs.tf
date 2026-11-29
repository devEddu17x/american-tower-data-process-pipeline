output "api_endpoint" {
  description = "Base HTTPS URL of the API Gateway HTTP API"
  value       = aws_apigatewayv2_api.this.api_endpoint
}

output "function_url" {
  description = "Direct Lambda Function URL (supports up to 90s cold-start inference)"
  value       = aws_lambda_function_url.proxy.function_url
}

output "lambda_function_name" {
  description = "Name of the inference API proxy Lambda"
  value       = aws_lambda_function.proxy.function_name
}
