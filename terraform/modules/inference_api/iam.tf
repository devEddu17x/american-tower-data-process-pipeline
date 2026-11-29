data "aws_iam_policy_document" "lambda_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "proxy_role" {
  name               = "${var.project_name}-${var.environment}-inference-api-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json

  tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

data "aws_iam_policy_document" "proxy_permissions" {
  statement {
    sid    = "InvokeAndDescribeSageMaker"
    effect = "Allow"
    actions = [
      "sagemaker:InvokeEndpoint",
      "sagemaker:DescribeEndpoint"
    ]
    resources = [var.sagemaker_endpoint_arn]
  }

  statement {
    sid    = "ReadGoldWebApi"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:ListBucket"
    ]
    resources = [
      var.gold_bucket_arn,
      "${var.gold_bucket_arn}/web_api/*"
    ]
  }

  statement {
    sid    = "CloudWatchLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents"
    ]
    resources = ["arn:aws:logs:*:*:*"]
  }
}

resource "aws_iam_role_policy" "proxy_policy" {
  name   = "${var.project_name}-${var.environment}-inference-api-policy"
  role   = aws_iam_role.proxy_role.id
  policy = data.aws_iam_policy_document.proxy_permissions.json
}
