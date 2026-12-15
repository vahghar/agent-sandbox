variable "name_prefix" {
  description = "Prefix applied to all networking resource names."
  type        = string
}

variable "location" {
  description = "Azure region for networking resources."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group name where networking resources are deployed."
  type        = string
}

variable "vnet_cidr" {
  description = "CIDR block for the virtual network."
  type        = string
  default     = "10.20.0.0/16"
}

variable "subnet_cidr" {
  description = "CIDR block for the Firecracker host subnet."
  type        = string
  default     = "10.20.1.0/24"
}

variable "allowed_ssh_cidr" {
  description = "Source CIDR allowed to SSH into the host (port 22)."
  type        = string
}

variable "allowed_api_cidr" {
  description = "Source CIDR allowed to reach the Control Plane API (defaults to allowed_ssh_cidr)."
  type        = string
  default     = null
}

variable "api_port" {
  description = "TCP port exposed by the FastAPI Control Plane."
  type        = number
  default     = 8080
}

variable "tags" {
  description = "Resource tags."
  type        = map(string)
  default     = {}
}
