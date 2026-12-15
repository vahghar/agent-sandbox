variable "name_prefix" {
  description = "Prefix applied to VM and NIC names."
  type        = string
}

variable "location" {
  description = "Azure region for the Firecracker host."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group name."
  type        = string
}

variable "subnet_id" {
  description = "Subnet ID where the VM NIC is attached."
  type        = string
}

variable "public_ip_id" {
  description = "Public IP ID attached to the VM NIC."
  type        = string
}

variable "vm_size" {
  description = "Azure VM SKU (must support nested virtualization /dev/kvm, e.g. Standard_D2s_v5)."
  type        = string
  default     = "Standard_D2s_v5"
}

variable "os_disk_size_gb" {
  description = "OS disk size in GiB."
  type        = number
  default     = 64
}

variable "admin_username" {
  description = "Admin SSH user on the Ubuntu host."
  type        = string
  default     = "azureuser"
}

variable "ssh_public_key" {
  description = "SSH public key for host administration."
  type        = string
}

variable "firecracker_version" {
  description = "Firecracker release tag to install via cloud-init."
  type        = string
  default     = "v1.18.0"
}

variable "guest_kernel_url" {
  description = "URL for the uncompressed x86_64 guest Linux kernel (vmlinux)."
  type        = string
  default     = "https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/v1.11/x86_64/vmlinux-5.10.225"
}

variable "auto_shutdown_enabled" {
  description = "Whether to enable nightly VM auto-shutdown for cost protection."
  type        = bool
  default     = true
}

variable "auto_shutdown_time" {
  description = "Daily auto-shutdown time in HHmm 24-hour format."
  type        = string
  default     = "2300"
}

variable "auto_shutdown_timezone" {
  description = "IANA/Windows timezone for the auto-shutdown schedule."
  type        = string
  default     = "UTC"
}

variable "tags" {
  description = "Resource tags."
  type        = map(string)
  default     = {}
}
