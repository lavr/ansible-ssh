import os
import subprocess
from unittest.mock import patch, call
import pytest
from ansible_ssh.cli import render_inventory_value, main


# --- render_inventory_value ---

class TestRenderInventoryValue:
    def test_plain_string(self):
        assert render_inventory_value("-o Foo=bar", {}) == "-o Foo=bar"

    def test_non_string_passthrough_int(self):
        assert render_inventory_value(22, {}) == 22

    def test_non_string_passthrough_none(self):
        assert render_inventory_value(None, {}) is None

    def test_non_string_passthrough_list(self):
        val = [1, 2, 3]
        assert render_inventory_value(val, {}) is val

    def test_simple_variable(self):
        result = render_inventory_value("{{ host }}", {"host": "example.com"})
        assert result == "example.com"

    def test_variable_with_surrounding_text(self):
        result = render_inventory_value(
            '-o ProxyCommand="ssh {{ bastion }} -W %h:%p"',
            {"bastion": "jump.example.com"},
        )
        assert result == '-o ProxyCommand="ssh jump.example.com -W %h:%p"'

    def test_undefined_variable_does_not_raise(self):
        result = render_inventory_value("{{ missing_var }}", {})
        # ChainableUndefined renders as empty string
        assert "{{" not in result

    def test_chained_undefined_attribute(self):
        result = render_inventory_value("{{ obj.attr }}", {})
        assert "{{" not in result

    def test_strips_whitespace(self):
        result = render_inventory_value("  hello  ", {})
        assert result == "hello"

    def test_complex_jinja_with_filters(self):
        """Real-world template from ansible inventory with ssh_profiles."""
        template = (
            "{{\n"
            "  [\n"
            "    ssh_profiles[ssh_profile].common_args | default(''),\n"
            "    ssh_profiles[ssh_profile].jump_args   | default(''),\n"
            "  ]\n"
            "  | reject('equalto', '')\n"
            "  | join(' ')\n"
            "}}"
        )
        variables = {
            "ssh_profiles": {
                "prod": {
                    "common_args": "-o StrictHostKeyChecking=no",
                    "jump_args": "-o ProxyJump=bastion.example.com",
                }
            },
            "ssh_profile": "prod",
        }
        result = render_inventory_value(template, variables)
        assert result == "-o StrictHostKeyChecking=no -o ProxyJump=bastion.example.com"

    def test_complex_jinja_empty_profiles(self):
        """ssh_profiles is empty dict — should render to empty string."""
        template = (
            "{{\n"
            "  [\n"
            "    ssh_profiles[ssh_profile].common_args | default(''),\n"
            "    ssh_profiles[ssh_profile].jump_args   | default(''),\n"
            "  ]\n"
            "  | reject('equalto', '')\n"
            "  | join(' ')\n"
            "}}"
        )
        variables = {"ssh_profiles": {}, "ssh_profile": "dnkom"}
        result = render_inventory_value(template, variables)
        assert result == ""

    def test_partial_profile(self):
        """ssh_profiles has common_args but no jump_args."""
        template = (
            "{{\n"
            "  [\n"
            "    ssh_profiles[ssh_profile].common_args | default(''),\n"
            "    ssh_profiles[ssh_profile].jump_args   | default(''),\n"
            "  ]\n"
            "  | reject('equalto', '')\n"
            "  | join(' ')\n"
            "}}"
        )
        variables = {
            "ssh_profiles": {"prod": {"common_args": "-o Foo=bar"}},
            "ssh_profile": "prod",
        }
        result = render_inventory_value(template, variables)
        assert result == "-o Foo=bar"


# --- main() integration tests with mocked subprocesses ---

ANSIBLE_INVENTORY_YAML = """\
ansible_host: 10.0.0.1
ansible_user: deploy
ansible_port: 2222
"""

ANSIBLE_INVENTORY_YAML_WITH_JINJA = """\
ansible_host: 10.0.0.1
ansible_ssh_common_args: "-o ProxyJump={{ bastion }}"
bastion: jump.example.com
"""

ANSIBLE_INVENTORY_YAML_MINIMAL = """\
ansible_host: 10.0.0.1
"""

ANSIBLE_CONFIG_DUMP = """\
ANSIBLE_SSH_ARGS(default) = -C -o ControlMaster=auto -o ControlPersist=60s
DEFAULT_REMOTE_USER(default) = None
DEFAULT_PRIVATE_KEY_FILE(default) = None
"""

ANSIBLE_CONFIG_DUMP_WITH_USER = """\
ANSIBLE_SSH_ARGS(default) = None
DEFAULT_REMOTE_USER(/etc/ansible/ansible.cfg) = admin
DEFAULT_PRIVATE_KEY_FILE(/etc/ansible/ansible.cfg) = /home/admin/.ssh/id_rsa
"""


def mock_check_output_factory(inventory_yaml, config_dump):
    """Return a side_effect function that returns different output per command."""
    def side_effect(cmd, **kwargs):
        if cmd[0] == "ansible-inventory":
            return inventory_yaml.encode()
        if cmd[0] == "ansible-config":
            return config_dump.encode()
        if cmd[0] == "ansible":
            return b"  hosts (0):\n"
        raise ValueError(f"Unexpected command: {cmd}")
    return side_effect


class TestMainDryRun:
    @patch("os.system")
    @patch("subprocess.check_output")
    def test_basic_host(self, mock_subproc, mock_system):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        mock_system.assert_not_called()

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_ssh_args_with_user_port_host(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "10.0.0.1" in captured.out
        assert "-l deploy" in captured.out
        assert "-p 2222" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_ssh_config_args_included(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "ControlMaster=auto" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_jinja_ssh_common_args_rendered(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_WITH_JINJA, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "ProxyJump=jump.example.com" in captured.out
        assert "{{" not in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_user_override(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "-u", "root", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "-l root" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_become_sets_root(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "-b", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "-l root" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_keyfile_argument(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "-k", "/tmp/key", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "-i /tmp/key" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_verbose_flag(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "-v", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "ssh -v" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_remote_command(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost", "--", "uptime"]):
            main()
        captured = capsys.readouterr()
        assert captured.out.rstrip().endswith("uptime")

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_ssh_extra_args(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "--ssh-extra-args=-o Foo=bar", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "-o Foo=bar" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_inventory_flag_passed_to_ansible(self, mock_subproc, mock_system):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "-i", "staging/hosts", "myhost"]):
            main()
        # Check ansible-inventory was called with -i staging/hosts
        inventory_call = mock_subproc.call_args_list[0]
        assert "-i" in inventory_call[0][0]
        assert "staging/hosts" in inventory_call[0][0]

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_config_default_user_and_keyfile(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP_WITH_USER
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "-l admin" in captured.out
        assert "-i /home/admin/.ssh/id_rsa" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_inventory_user_overrides_config_user(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML, ANSIBLE_CONFIG_DUMP_WITH_USER
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        # ansible_user=deploy from inventory should override DEFAULT_REMOTE_USER=admin from config
        assert "-l deploy" in captured.out

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_host_fallback_when_no_ansible_host(self, mock_subproc, mock_system, capsys):
        mock_subproc.side_effect = mock_check_output_factory(
            "some_var: value\n", ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        # Should use the CLI host name as ssh target
        assert captured.out.rstrip().endswith("myhost")

    @patch("os.system")
    @patch("subprocess.check_output")
    def test_without_dry_run_calls_os_system(self, mock_subproc, mock_system):
        mock_subproc.side_effect = mock_check_output_factory(
            ANSIBLE_INVENTORY_YAML_MINIMAL, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "myhost"]):
            main()
        mock_system.assert_called_once()
        cmd = mock_system.call_args[0][0]
        assert cmd.startswith("ssh ")
        assert "10.0.0.1" in cmd


class TestMainNoHost:
    @patch("subprocess.check_output", return_value=b"  hosts (3):\n    web1\n    web2\n    db1\n")
    def test_no_host_lists_and_exits(self, mock_subproc, capsys):
        with patch("sys.argv", ["ansible-ssh"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "You must specify one host" in captured.out

    @patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "ansible"))
    def test_no_host_handles_ansible_error(self, mock_subproc, capsys):
        with patch("sys.argv", ["ansible-ssh"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
        assert exc_info.value.code == 1


class TestMainErrors:
    @patch("subprocess.check_output")
    def test_inventory_fetch_error(self, mock_subproc, capsys):
        def side_effect(cmd, **kwargs):
            if cmd[0] == "ansible-inventory":
                err = subprocess.CalledProcessError(1, "ansible-inventory")
                err.output = b"host not found"
                raise err
            raise ValueError(f"Unexpected: {cmd}")
        mock_subproc.side_effect = side_effect
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "badhost"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Error fetching inventory" in captured.out

    @patch("subprocess.check_output")
    def test_config_fetch_error(self, mock_subproc, capsys):
        def side_effect(cmd, **kwargs):
            if cmd[0] == "ansible-inventory":
                return ANSIBLE_INVENTORY_YAML_MINIMAL.encode()
            if cmd[0] == "ansible-config":
                raise subprocess.CalledProcessError(1, "ansible-config")
            raise ValueError(f"Unexpected: {cmd}")
        mock_subproc.side_effect = side_effect
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Error fetching Ansible config" in captured.out


class TestWarningFiltering:
    @patch("os.system")
    @patch("subprocess.check_output")
    def test_warning_lines_stripped_from_inventory(self, mock_subproc, mock_system, capsys):
        inventory_with_warnings = (
            "WARNING: some warning\n"
            "deprecation_foo: bar\n"
            "ansible_host: 10.0.0.5\n"
        )
        mock_subproc.side_effect = mock_check_output_factory(
            inventory_with_warnings, ANSIBLE_CONFIG_DUMP
        )
        with patch("sys.argv", ["ansible-ssh", "--dry-run", "myhost"]):
            main()
        captured = capsys.readouterr()
        assert "10.0.0.5" in captured.out
