variable "project" {
  description = "Project identifier."
  type        = string
  default     = "microboxes"
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "dev"
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "eastus2"
}

variable "vnet_cidr" {
  description = "VNet CIDR block."
  type        = string
  default     = "10.20.0.0/16"
}

variable "subnet_cidr" {
  description = "Subnet CIDR block."
  type        = string
  default     = "10.20.1.0/24"
}

variable "allowed_ssh_cidr" {
  description = "CIDR allowed to SSH to the Firecracker host."
  type        = string
}

variable "allowed_api_cidr" {
  description = "CIDR allowed to reach the Control Plane API (defaults to allowed_ssh_cidr)."
  type        = string
  default     = null
}

variable "api_port" {
  description = "Control Plane API port."
  type        = number
  default     = 8080
}

variable "vm_size" {
  description = "Azure VM SKU supporting nested virtualization."
  type        = string
  default     = "Standard_D2s_v5"
}

variable "ssh_public_key" {
  description = "SSH public key for the Firecracker host."
  type        = string
}

variable "firecracker_version" {
  description = "Firecracker release tag."
  type        = string
  default     = "v1.18.0"
}

variable "auto_shutdown_enabled" {
  description = "Enable nightly auto-shutdown."
  type        = bool
  default     = true
}

variable "auto_shutdown_time" {
  description = "Daily auto-shutdown time in HHmm."
  type        = string
  default     = "2300"
}

variable "auto_shutdown_timezone" {
  description = "Timezone for auto-shutdown."
  type        = string
  default     = "UTC"
}

variable "tags" {
  description = "Additional resource tags."
  type        = map(string)
  default     = {}
}
