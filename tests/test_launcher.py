import pytest

import remote_ops_workspace.launcher as launcher_module
from remote_ops_workspace.launcher import LauncherError, build_launch_plan
from remote_ops_workspace.models import Profile, Tunnel


def test_ssh_command_builder() -> None:
    profile = Profile(name="lab", protocol="ssh", host="192.0.2.10", port=2222, username="admin")
    plan = build_launch_plan(profile)
    assert plan.command == ["ssh", "-p", "2222", "admin@192.0.2.10"]


@pytest.mark.parametrize("host", ["::1", "[::1]", "fe80::1%eth0"])
@pytest.mark.parametrize("username", [None, "operator"])
def test_sftp_brackets_ipv6_host(host, username) -> None:
    profile = Profile(
        name="ipv6", protocol="sftp", host=host, username=username, port=2222,
    )
    destination = f"[{host.strip('[]')}]"
    if username:
        destination = f"{username}@{destination}"
    assert build_launch_plan(profile).command == ["sftp", "-P", "2222", destination]


def test_sshv1_requires_explicit_insecure_opt_in() -> None:
    profile = Profile(name="legacy", protocol="ssh1", host="192.0.2.10", username="admin")
    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "allow_insecure_sshv1=true" in str(exc)
        assert "legacy_target=windows-xp-32" in str(exc)
        assert "allow_legacy_crypto=true" in str(exc)
    else:
        raise AssertionError("SSHv1 launch should require explicit insecure opt-in")


def test_sshv1_rejects_generic_xp_legacy_target_aliases() -> None:
    for legacy_target in ("xp", "winxp", "windows-xp", "windows-xp-x86", "windows-xp-x64"):
        profile = Profile(
            name="legacy",
            protocol="ssh1",
            host="192.0.2.10",
            username="admin",
            options={
                "allow_insecure_sshv1": "true",
                "legacy_target": legacy_target,
                "allow_legacy_crypto": "true",
            },
        )
        try:
            build_launch_plan(profile)
        except LauncherError as exc:
            assert "legacy_target=windows-xp-32 or windows-xp-64" in str(exc)
        else:
            raise AssertionError(f"generic XP legacy target alias {legacy_target!r} should be rejected")


def test_sshv1_requires_legacy_target_key() -> None:
    profile = Profile(
        name="legacy",
        protocol="ssh1",
        host="192.0.2.10",
        username="admin",
        options={
            "allow_insecure_sshv1": "true",
            "legacy_platform": "windows-xp-32",
            "allow_legacy_crypto": "true",
        },
    )
    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "legacy_target=windows-xp-32 or windows-xp-64" in str(exc)
    else:
        raise AssertionError("legacy_platform must not unlock SSHv1 launch")


def test_sshv1_command_builder_is_explicit_legacy_mode() -> None:
    profile = Profile(
        name="legacy",
        protocol="ssh1",
        host="192.0.2.10",
        username="admin",
        options={
            "allow_insecure_sshv1": "true",
            "legacy_target": "windows-xp-32",
            "allow_legacy_crypto": "true",
        },
    )
    plan = build_launch_plan(profile)
    assert plan.command == ["ssh", "-1", "-p", "22", "admin@192.0.2.10"]
    assert any("allow_insecure_sshv1=true" in note for note in plan.notes)
    assert any("protocol v1 cannot provide modern SSH security" in note for note in plan.notes)


def test_sshv1_alias_command_builder() -> None:
    profile = Profile(
        name="legacy",
        protocol="sshv1",
        host="192.0.2.10",
        options={
            "allow_unsafe_sshv1": "yes",
            "legacy_target": "windows-xp-64",
            "allow_insecure_legacy_crypto": "yes",
        },
    )
    plan = build_launch_plan(profile)
    assert plan.command[:3] == ["ssh", "-1", "-p"]


def test_cleartext_protocols_require_explicit_per_profile_opt_in() -> None:
    for protocol in ("ftp", "rlogin", "rsh", "telnet"):
        profile = Profile(name=f"legacy-{protocol}", protocol=protocol, host="192.0.2.10")
        try:
            build_launch_plan(profile)
        except LauncherError as exc:
            assert protocol in str(exc)
            assert "cleartext legacy protocol" in str(exc)
            assert "allow_insecure_cleartext=true" in str(exc)
            assert "per-profile" in str(exc)
        else:
            raise AssertionError(f"{protocol} launch should require explicit cleartext opt-in")


def test_cleartext_protocols_allow_only_explicit_per_profile_exception() -> None:
    for protocol, port in (("ftp", 21), ("rlogin", 513), ("rsh", 514), ("telnet", 23)):
        profile = Profile(
            name=f"legacy-{protocol}",
            protocol=protocol,
            host="192.0.2.10",
            options={"allow_insecure_cleartext": "true"},
        )
        plan = build_launch_plan(profile)
        assert plan.command == [protocol, "192.0.2.10", str(port)]
        assert any("provides no transport encryption" in note for note in plan.notes)
        assert any("isolated networks" in note for note in plan.notes)


def test_weak_ssh_algorithms_require_isolated_legacy_target() -> None:
    profile = Profile(
        name="legacy",
        protocol="ssh",
        host="192.0.2.10",
        options={"kex_algorithms": "+diffie-hellman-group1-sha1"},
    )
    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "diffie-hellman-group1-sha1" in str(exc)
        assert "allow_legacy_crypto=true" in str(exc)
    else:
        raise AssertionError("weak SSH algorithms should require explicit isolated legacy opt-in")


def test_weak_ssh_algorithms_reject_generic_xp_legacy_target_alias() -> None:
    profile = Profile(
        name="legacy",
        protocol="ssh",
        host="192.0.2.10",
        options={
            "kex_algorithms": "+diffie-hellman-group1-sha1",
            "legacy_target": "windows-xp",
            "allow_legacy_crypto": "true",
        },
    )
    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "legacy_target=windows-xp-32" in str(exc)
        assert "allow_legacy_crypto=true" in str(exc)
    else:
        raise AssertionError("generic XP legacy target alias should not unlock weak SSH algorithms")


def test_weak_ssh_algorithms_allow_explicit_xp_remote_target_profile() -> None:
    profile = Profile(
        name="legacy",
        protocol="ssh",
        host="192.0.2.10",
        options={
            "host_key_algorithms": "+ssh-rsa",
            "legacy_target": "windows-xp-64",
            "allow_legacy_crypto": "true",
        },
    )
    plan = build_launch_plan(profile)
    assert "HostKeyAlgorithms=+ssh-rsa" in plan.command


def test_ssh_tunnel_builder() -> None:
    profile = Profile(
        name="tunnel",
        protocol="ssh",
        host="192.0.2.10",
        username="admin",
        tunnels=[Tunnel(mode="local", local_port=15432, remote_host="127.0.0.1", remote_port=5432)],
    )
    plan = build_launch_plan(profile)
    assert "-L" in plan.command
    assert "127.0.0.1:15432:127.0.0.1:5432" in plan.command


def test_rdp_command_builder_is_safe_list() -> None:
    profile = Profile(name="win", protocol="rdp", host="192.0.2.20", username="administrator")
    plan = build_launch_plan(profile)
    assert isinstance(plan.command, list)
    assert any("192.0.2.20" in part for part in plan.command)


def test_rdp_brackets_ipv6_and_rejects_port_in_hostname(monkeypatch) -> None:
    monkeypatch.setattr(launcher_module, "_is_windows", lambda: True)
    for host in ("2001:db8::20", "[2001:db8::20]"):
        profile = Profile(name="win", protocol="rdp", host=host, port=3390)
        assert build_launch_plan(profile).command == ["mstsc", "/v:[2001:db8::20]:3390"]
    with pytest.raises(LauncherError, match="set the port separately"):
        build_launch_plan(Profile(name="win", protocol="rdp", host="win.example.invalid:3390"))


def test_rdp_native_security_requires_isolated_legacy_target() -> None:
    profile = Profile(
        name="xp-rdp",
        protocol="rdp",
        host="192.0.2.20",
        options={"security": "rdp", "allow_legacy_rdp_security": "true"},
    )

    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "legacy_target=windows-xp-32/windows-xp-64" in str(exc)
        assert "allow_legacy_rdp_security=true" in str(exc)
    else:
        raise AssertionError("RDP native security should require an isolated XP legacy target")


def test_rdp_native_security_rejects_generic_xp_legacy_target_aliases() -> None:
    for legacy_target in ("xp", "winxp", "windows-xp", "windows-xp-x86", "windows-xp-x64"):
        profile = Profile(
            name="xp-rdp",
            protocol="rdp",
            host="192.0.2.20",
            options={
                "security": "rdp",
                "legacy_target": legacy_target,
                "allow_legacy_rdp_security": "true",
            },
        )

        try:
            build_launch_plan(profile)
        except LauncherError as exc:
            assert "legacy_target=windows-xp-32/windows-xp-64" in str(exc)
        else:
            raise AssertionError(f"generic XP legacy target alias {legacy_target!r} should be rejected")


def test_rdp_native_security_requires_legacy_target_key() -> None:
    profile = Profile(
        name="xp-rdp",
        protocol="rdp",
        host="192.0.2.20",
        options={
            "security": "rdp",
            "legacy_platform": "windows-xp-32",
            "allow_legacy_rdp_security": "true",
        },
    )

    try:
        build_launch_plan(profile)
    except LauncherError as exc:
        assert "legacy_target=windows-xp-32/windows-xp-64" in str(exc)
    else:
        raise AssertionError("legacy_platform must not unlock RDP native security")


def test_rdp_native_security_uses_explicit_freerdp_security_mode(monkeypatch) -> None:
    monkeypatch.setattr(launcher_module, "_is_windows", lambda: False)
    monkeypatch.setattr(launcher_module, "_first_available", lambda _executables: "xfreerdp")
    profile = Profile(
        name="xp-rdp",
        protocol="rdp",
        host="192.0.2.20",
        options={
            "security": "rdp",
            "legacy_target": "windows-xp-32",
            "allow_legacy_rdp_security": "true",
        },
    )

    plan = launcher_module.build_launch_plan(profile)

    assert "/sec:rdp" in plan.command
    assert any("isolated XP remote targets" in note for note in plan.notes)


def test_https_command_builder() -> None:
    profile = Profile(name="web", protocol="https", url="https://192.0.2.1")
    plan = build_launch_plan(profile)
    assert plan.command[-1] == profile.url


def test_kubernetes_exec_adapter_builds_safe_interactive_kubectl_command(monkeypatch) -> None:
    monkeypatch.setattr(launcher_module, "_first_available", lambda _executables: "kubectl")
    profile = Profile(
        name="api-pod",
        protocol="kubernetes",
        host="api-0",
        options={
            "context": "production",
            "namespace": "operations",
            "container": "api",
            "shell": "/bin/bash -l",
        },
    )

    plan = launcher_module.build_launch_plan(profile)

    assert plan.command == [
        "kubectl",
        "--context",
        "production",
        "--namespace",
        "operations",
        "exec",
        "--stdin",
        "--tty",
        "api-0",
        "--container",
        "api",
        "--",
        "/bin/bash",
        "-l",
    ]
    assert any("credentials are not placed in argv" in note for note in plan.notes)


def test_winrm_defaults_to_tls_and_prompts_for_username_without_leaking_credential_ref(monkeypatch) -> None:
    monkeypatch.setattr(launcher_module, "_first_available", lambda _executables: "pwsh")
    profile = Profile(
        name="windows-admin",
        protocol="winrm",
        host="winrm.example.invalid",
        username="Administrator",
        credential_ref="vault://ops/winrm",
    )

    plan = launcher_module.build_launch_plan(profile)

    assert plan.command[:4] == ["pwsh", "-NoLogo", "-NoExit", "-Command"]
    assert "-UseSSL" in plan.command[-1]
    assert "Get-Credential -UserName 'Administrator'" in plan.command[-1]
    assert "vault://ops/winrm" not in plan.command[-1]
    assert any("HTTPS by default" in note for note in plan.notes)


def test_winrm_http_requires_explicit_xp_scoped_insecure_opt_in(monkeypatch) -> None:
    monkeypatch.setattr(launcher_module, "_first_available", lambda _executables: "pwsh")
    profile = Profile(
        name="xp-admin",
        protocol="winrm",
        host="192.0.2.20",
        options={"transport": "http"},
    )

    try:
        launcher_module.build_launch_plan(profile)
    except LauncherError as exc:
        assert "allow_insecure_winrm_http=true" in str(exc)
    else:
        raise AssertionError("WinRM HTTP should require an explicit XP-scoped opt-in")

    profile.options.update({"legacy_target": "windows-xp-64", "allow_insecure_winrm_http": "true"})
    plan = launcher_module.build_launch_plan(profile)
    assert "-UseSSL" not in plan.command[-1]
    assert "-Port 5985" in plan.command[-1]
