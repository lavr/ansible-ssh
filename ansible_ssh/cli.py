#!/usr/bin/env python3

import os
import subprocess
import sys
import yaml
from argparse import ArgumentParser
from jinja2 import Environment, ChainableUndefined


def render_inventory_value(raw_value, variables):
    if not isinstance(raw_value, str):
        return raw_value
    rendered = Environment(undefined=ChainableUndefined).from_string(raw_value).render(**variables)
    if isinstance(rendered, str):
        rendered = rendered.strip()
    return rendered


def main():
    parser = ArgumentParser(
        prog="ansible-ssh",
        description="SSH into hosts using connection details from Ansible inventory",
    )
    parser.add_argument("--inventory", '-i', help='Ansible inventory file to use instead of the one defined in ansible.cfg')
    parser.add_argument(
        "--extra-vars",
        "-e",
        action="append",
        default=[],
        help='Set additional variables as key=value or YAML/JSON, if filename prepend with @',
    )
    parser.add_argument("--key-file", '-k', dest="keyfile", help='SSH private key file to use instead of the default for the user')
    parser.add_argument(
        "--ssh-extra-args",
        action="append",
        default=[],
        help='Additional arguments to pass to ssh (can be specified multiple times)',
    )
    parser.add_argument("--user", '-u', '-l', dest="user", help='Override the user defined in Ansible inventory file')
    parser.add_argument("--verbose", '-v', action="store_true", dest="verbose", default=False, help='Pass verbose flag to SSH command')
    parser.add_argument("--become", '-b', action="store_true", dest="become", default=False, help='SSH as root instead of the inventory-supplied account')
    parser.add_argument("--dry-run", action="store_true", dest="dry_run", default=False, help='Print resolved SSH command and exit')
    parser.add_argument("host", nargs='?', help='The host to SSH into, if not provided, a list of available hosts in current inventory file is printed')
    parser.add_argument("command", nargs='*', help='Command to execute on the remote host (put after --)')
    args = parser.parse_args()

    inventory_args = []
    ssh_args = ['ssh']
    clean_inventory = ""
    ssh_user = None
    ansible_ssh_config_args = ""
    ansible_ssh_default_user = None
    ansible_ssh_default_keyfile = None

    if args.inventory:
        inventory_args += ['-i', args.inventory]
    for extra_vars in args.extra_vars:
        inventory_args += ['-e', extra_vars]

    if not args.host:
        print("You must specify one host to SSH into")
        try:
            hostlist = subprocess.check_output(['ansible', '--list-hosts', 'all'] + inventory_args).decode('utf-8')
            print(hostlist)
        except subprocess.CalledProcessError as e:
            print(f"Error listing hosts: {e}")
        sys.exit(1)

    host = args.host
    inventory_args += ['--yaml', '--host', host]

    # Add key file and verbosity to SSH arguments
    if args.keyfile:
        ssh_args += ['-i', args.keyfile]
    if args.verbose:
        ssh_args += ['-v']

    # Fetch inventory data
    try:
        inventory = subprocess.check_output(['ansible-inventory'] + inventory_args).decode('utf-8')
    except subprocess.CalledProcessError as e:
        print(f"Error fetching inventory: {e.output.decode('utf-8')}")
        sys.exit(1)

    for line in inventory.splitlines():
        if not line.startswith("WARNING") and not line.startswith("deprecation_"):
            clean_inventory += line + '\n'

    # Parse inventory
    inv = yaml.safe_load(clean_inventory) or {}

    # Read SSH defaults from Ansible config
    try:
        nocolor_env = {**os.environ, 'ANSIBLE_NOCOLOR': '1', 'ANSIBLE_FORCE_COLOR': '0'}
        ansible_config = subprocess.check_output(['ansible-config', 'dump'], env=nocolor_env).decode('utf-8')
        for line in ansible_config.splitlines():
            if 'ANSIBLE_SSH_ARGS' in line:
                ansible_ssh_config_args = line.split(' = ')[1]
            elif 'DEFAULT_REMOTE_USER' in line:
                ansible_ssh_default_user = line.split(' = ')[1]
            elif 'DEFAULT_PRIVATE_KEY_FILE' in line and not line.endswith('None'):
                ansible_ssh_default_keyfile = line.split(' = ')[1]
    except subprocess.CalledProcessError as e:
        print(f"Error fetching Ansible config: {e}")
        sys.exit(1)

    # Add SSH args from config/inventory, rendering Jinja hostvars when needed
    if ansible_ssh_config_args and ansible_ssh_config_args != 'None':
        ssh_args += [ansible_ssh_config_args]
    if 'ansible_ssh_common_args' in inv:
        rendered_common_args = render_inventory_value(inv['ansible_ssh_common_args'], inv)
        if rendered_common_args and '{{' not in rendered_common_args and '{%' not in rendered_common_args:
            ssh_args += [rendered_common_args]
    if 'ansible_ssh_extra_args' in inv:
        rendered_extra_args = render_inventory_value(inv['ansible_ssh_extra_args'], inv)
        if rendered_extra_args and '{{' not in rendered_extra_args and '{%' not in rendered_extra_args:
            ssh_args += [rendered_extra_args]
    for extra_ssh_args in args.ssh_extra_args:
        if extra_ssh_args:
            ssh_args += [extra_ssh_args]

    # Determine SSH user (set only when explicitly configured/requested)
    if ansible_ssh_default_user and ansible_ssh_default_user != 'None':
        ssh_user = ansible_ssh_default_user
    if 'ansible_user' in inv:
        ssh_user = inv['ansible_user']
    if args.user:
        ssh_user = args.user
    elif args.become:
        ssh_user = 'root'

    if ansible_ssh_default_keyfile:
        ssh_args += ['-i', ansible_ssh_default_keyfile]
    if ssh_user and ssh_user != 'None':
        ssh_args += ['-l', ssh_user]

    if 'ansible_host' in inv:
        ssh_host = inv['ansible_host']
    else:
        ssh_host = host

    if 'ansible_port' in inv:
        ssh_args += ['-p', str(inv['ansible_port'])]

    ssh_args.append(ssh_host)

    # Append remote command if provided (everything after --)
    if args.command:
        ssh_args += args.command

    # Execute SSH command
    command = ' '.join(ssh_args)
    print(f"Executing: {command}")
    if not args.dry_run:
        os.system(command)


if __name__ == '__main__':
    main()
