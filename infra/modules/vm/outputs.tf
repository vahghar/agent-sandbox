output "vm_id" {
  description = "Azure Resource ID of the Firecracker host VM."
  value       = azurerm_linux_virtual_machine.this.id
}

output "vm_name" {
  description = "Name of the Firecracker host VM."
  value       = azurerm_linux_virtual_machine.this.name
}

output "private_ip_address" {
  description = "Private IP address of the Firecracker host VM."
  value       = azurerm_network_interface.this.private_ip_address
}

output "principal_id" {
  description = "System-assigned managed identity principal ID of the VM."
  value       = azurerm_linux_virtual_machine.this.identity[0].principal_id
}
