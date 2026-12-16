variable "aws_region" {
  description = "AWS Region"
  type        = string
  default     = "ap-south-1"
}


variable "project_name" {
  description = "project name"
  type        = string
  default     = "ignite-backend"
}

variable "vpc-id" {
  description = "VPC IDs"
  type        = string
  default     = "vpc-0eaad536c8877b7f4"
}

variable "public_subnet_ids" {
  description = "Existing public subnet IDs in distinct Availability Zones"
  type        = list(string)
  default     = ["subnet-089434db8b68ce678"]
}

variable "public_subnet_cidr" {
  description = "CIDR block for the additional public subnet"
  type        = string
  default     = "10.0.3.0/24"
}

variable "public_subnet_az" {
  description = "Availability Zone for the additional public subnet"
  type        = string
  default     = "ap-south-1b"
}