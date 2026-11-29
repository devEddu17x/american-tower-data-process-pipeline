module "networking" {
  source = "../../modules/networking"
  my_ip  = var.my_ip
}

module "iam" {
  source       = "../../modules/iam"
  project_name = var.project_name
  environment  = var.environment
}

module "iam_to_emr_integration" {
  source                   = "../../modules/integrations/iam_to_emr"
  instance_profile_arn     = module.iam.emr_ec2_instance_profile_arn
  instance_profile_name    = module.iam.emr_ec2_instance_profile_name
  service_role_arn         = module.iam.emr_service_role_arn
  service_role_name        = module.iam.emr_service_role_name
  iam_dependency_ids       = module.iam.iam_dependency_ids
  propagation_wait_seconds = 15
}

# Central Data Lake S3 Bucket (Protected from accidental deletion)
module "s3_datalake" {
  source        = "../../modules/s3"
  project_name  = var.project_name
  environment   = var.environment
  force_destroy = false
}

# Consumption Catalog & Analytical Query Layer (Glue Data Catalog + Athena + QuickSight)
module "catalog" {
  source                = "../../modules/catalog"
  project_name          = var.project_name
  environment           = var.environment
  gold_bucket_id        = module.s3_datalake.gold_bucket_id
  gold_bucket_arn       = module.s3_datalake.bucket_arns["gold"]
  operations_bucket_id  = module.s3_datalake.operations_bucket_id
  operations_bucket_arn = module.s3_datalake.bucket_arns["operations"]
}

# Ephemeral SSH Key Pair Generation
resource "tls_private_key" "emr_ssh_key" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "aws_key_pair" "emr_key_pair" {
  count      = var.key_pair_name == null ? 1 : 0
  key_name   = "${var.project_name}-${var.environment}-emr-key"
  public_key = tls_private_key.emr_ssh_key.public_key_openssh

  tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "local_sensitive_file" "emr_private_key" {
  content         = tls_private_key.emr_ssh_key.private_key_pem
  filename        = "${path.module}/.ssh/${var.project_name}-${var.environment}-key.pem"
  file_permission = "0400"
}

# Securely publish the private key to SSM Parameter Store so all team members can fetch it
resource "aws_ssm_parameter" "emr_ssh_private_key" {
  name        = "/${var.project_name}/${var.environment}/emr_ssh_key"
  description = "Private SSH key for EMR Master node access"
  type        = "SecureString"
  value       = tls_private_key.emr_ssh_key.private_key_pem

  tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# Bootstrap script upload to artifacts bucket (S3 key stays unchanged for EMR stability)
resource "aws_s3_object" "bootstrap_script" {
  bucket = module.s3_datalake.artifacts_bucket_id
  key    = "scripts/bootstrap.sh"
  source = "${path.module}/../../services/emr/bootstrap.sh"
  etag   = filemd5("${path.module}/../../services/emr/bootstrap.sh")
}

# Incremental Ookla PySpark job script uploaded to artifacts bucket for EMR Steps
resource "aws_s3_object" "incremental_ookla_script" {
  bucket = module.s3_datalake.artifacts_bucket_id
  key    = "scripts/process_incremental_ookla.py"
  source = "${path.module}/../../services/emr/process_incremental_ookla.py"
  etag   = filemd5("${path.module}/../../services/emr/process_incremental_ookla.py")
}

# Event-driven Bronze -> EMR Step trigger (S3 incoming/ookla/*.parquet -> Lambda -> EMR Step -> Gold -> QuickSight)
module "bronze_trigger" {
  source                    = "../../modules/lambda"
  project_name              = var.project_name
  environment               = var.environment
  source_file_path          = "${path.module}/../../services/lambda/bronze-to-emr-trigger/trigger_emr.py"
  bronze_bucket_id          = module.s3_datalake.bronze_bucket_id
  bronze_bucket_arn         = module.s3_datalake.bucket_arns["bronze"]
  silver_bucket_id          = module.s3_datalake.silver_bucket_id
  gold_bucket_id            = module.s3_datalake.gold_bucket_id
  operations_bucket_id      = module.s3_datalake.operations_bucket_id
  incremental_script_s3_uri = "s3://${module.s3_datalake.artifacts_bucket_id}/${aws_s3_object.incremental_ookla_script.key}"
  bronze_manifest_uri       = "s3://${module.s3_datalake.operations_bucket_id}/manifests/bronze_latest.json"
  silver_manifest_uri       = "s3://${module.s3_datalake.operations_bucket_id}/manifests/silver_latest.json"
  quicksight_dataset_id     = module.catalog.quicksight_data_set_id

  depends_on = [aws_s3_object.incremental_ookla_script]
}

# SageMaker Serverless Inference (CPU, $0 idle) + ECR repository + IAM Execution Role
module "sagemaker" {
  source                     = "../../modules/sagemaker"
  project_name               = var.project_name
  environment                = var.environment
  aws_region                 = var.aws_region
  artifacts_bucket_id        = module.s3_datalake.artifacts_bucket_id
  artifacts_bucket_arn       = module.s3_datalake.bucket_arns["artifacts"]
  gold_bucket_id             = module.s3_datalake.gold_bucket_id
  gold_bucket_arn            = module.s3_datalake.bucket_arns["gold"]
  enable_sagemaker           = var.enable_sagemaker
  inference_image_tag        = var.sagemaker_image_tag
  serverless_memory_mb       = var.sagemaker_memory_mb
  serverless_max_concurrency = var.sagemaker_max_concurrency
}

# Production HTTPS Proxy (API Gateway + Lambda Function URL) -> SageMaker Serverless + S3 Gold Web API
module "inference_api" {
  count                   = var.enable_sagemaker ? 1 : 0
  source                  = "../../modules/inference_api"
  project_name            = var.project_name
  environment             = var.environment
  source_file_path        = "${path.module}/../../services/lambda/inference-api/handler.py"
  sagemaker_endpoint_name = module.sagemaker.sagemaker_endpoint_name
  sagemaker_endpoint_arn  = module.sagemaker.sagemaker_endpoint_arn
  gold_bucket_id          = module.s3_datalake.gold_bucket_id
  gold_bucket_arn         = module.s3_datalake.bucket_arns["gold"]
}

# Static Web Hosting for Astro frontend (Private S3 + OAC + CloudFront + GitHub Actions OIDC)
module "web_hosting" {
  source            = "../../modules/web_hosting"
  project_name      = var.project_name
  environment       = var.environment
  github_repository = var.web_github_repository
  github_branches   = var.web_github_branches
}

# EMR Cluster Engine
locals {
  selected_key_name = var.key_pair_name != null ? var.key_pair_name : aws_key_pair.emr_key_pair[0].key_name
}

module "emr" {
  count                = var.enable_emr ? 1 : 0
  source               = "../../modules/emr"
  project_name         = var.project_name
  environment          = var.environment
  public_subnet_id     = module.networking.public_subnet_id
  emr_master_sg_id     = module.networking.emr_master_sg_id
  emr_slave_sg_id      = module.networking.emr_slave_sg_id
  service_role_arn     = module.iam_to_emr_integration.service_role_arn
  instance_profile_arn = module.iam_to_emr_integration.instance_profile_arn
  key_pair_name        = local.selected_key_name
  bootstrap_s3_path    = "s3://${module.s3_datalake.artifacts_bucket_id}/${aws_s3_object.bootstrap_script.key}"
  bootstrap_args       = [module.s3_datalake.artifacts_bucket_id]
  log_uri              = "s3://${module.s3_datalake.artifacts_bucket_id}/logs/"
  master_instance_type = var.master_instance_type
  core_instance_type   = var.core_instance_type
  core_instance_count  = var.core_instance_count
  task_instance_type   = var.task_instance_type
  task_instance_count  = var.task_instance_count
  task_bid_price       = var.task_bid_price
  idle_timeout         = var.idle_timeout

  depends_on = [
    aws_s3_object.bootstrap_script
  ]
}

# VS Code Remote-SSH Config Generation
resource "local_file" "emr_ssh_config" {
  count   = var.enable_emr ? 1 : 0
  content = <<-EOT
    Host emr-studio
        HostName ${module.emr[0].master_public_dns}
        User hadoop
        IdentityFile ${abspath(local_sensitive_file.emr_private_key.filename)}
        StrictHostKeyChecking no
        UserKnownHostsFile /dev/null
        LogLevel ERROR
        LocalForward 18080 ${module.emr[0].master_public_dns}:18080
        LocalForward 4040 ${module.emr[0].master_public_dns}:4040
        LocalForward 8088 ${module.emr[0].master_public_dns}:8088
  EOT

  filename = "${path.module}/.ssh/config"
}


