output "resource_group_name" {
  description = "Name of the dev resource group."
  value       = data.azurerm_resource_group.this.name
}

output "network_resource_group_name" {
  description = "Name of the networking resource group."
  value       = azurerm_resource_group.networking.name
}

output "host_public_ip" {
  description = "Public IPv4 address of the Firecracker host."
  value       = module.networking.public_ip_address
}

output "host_private_ip" {
  description = "Private IPv4 address of the Firecracker host."
  value       = module.virtual_machine.private_ip_address
}

output "vm_name" {
  description = "Azure VM name."
  value       = module.virtual_machine.vm_name
}
