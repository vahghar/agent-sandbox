MicroVMs sit between Docker containers and actual VMs. 
Why use these for agents? Because Docker containers share the kernel with the host machine, making the machine at risk, and VMs for an agent execution are overkill. 
So here you just spin up an Azure VM with KVM and Firecracker using Terraform, pack a tiny offline Alpine image with a Python runner inside, and put a simple 
FastAPI server + UI in front of it so we can create microVMs, run code over vsock, and kill them when done.
