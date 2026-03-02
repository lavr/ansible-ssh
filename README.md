# ansible-ssh

SSH into hosts using connection details from your Ansible inventory.

Instead of looking up `ansible_host`, `ansible_user`, `ansible_port`, proxy settings, and SSH keys manually, just run:

```bash
ansible-ssh myhost
```

The tool reads your Ansible inventory (via `ansible-inventory` CLI) and builds the full `ssh` command with all the right arguments.

## Installation

```bash
pip install git+https://github.com/lavr/ansible-ssh.git
```

or with [pipx](https://pipx.pypa.io/):

```bash
pipx install git+https://github.com/lavr/ansible-ssh.git
```

**Prerequisite:** Ansible CLI tools (`ansible`, `ansible-inventory`, `ansible-config`) must be available in your `$PATH`. The tool calls them as subprocesses but does **not** require Ansible as a Python dependency.

## Usage

```bash
# SSH into a host from your inventory
ansible-ssh webserver1

# List all hosts in the current inventory
ansible-ssh

# Use a specific inventory file
ansible-ssh -i staging/hosts myhost

# SSH as a different user
ansible-ssh -u deploy myhost

# SSH as root
ansible-ssh -b myhost

# Pass extra variables
ansible-ssh -e "env=staging" myhost

# Preview the SSH command without executing
ansible-ssh --dry-run myhost

# Run a command on the remote host
ansible-ssh myhost -- uptime

# Pass additional SSH arguments
ansible-ssh --ssh-extra-args="-o StrictHostKeyChecking=no" myhost

# Use a specific SSH key
ansible-ssh -k ~/.ssh/deploy_key myhost

# Verbose SSH output
ansible-ssh -v myhost
```

## What it reads from inventory

The tool picks up these Ansible variables and translates them into SSH arguments:

| Ansible variable | SSH argument |
|---|---|
| `ansible_host` | target hostname |
| `ansible_user` | `-l <user>` |
| `ansible_port` | `-p <port>` |
| `ansible_ssh_common_args` | appended to ssh args |
| `ansible_ssh_extra_args` | appended to ssh args |

It also reads `ANSIBLE_SSH_ARGS`, `DEFAULT_REMOTE_USER`, and `DEFAULT_PRIVATE_KEY_FILE` from `ansible-config dump`.

Jinja2 expressions in inventory values (e.g., `ansible_ssh_common_args: "-o ProxyCommand='ssh {{ bastion }}'"`) are rendered using the host's variables.

## License

MIT
