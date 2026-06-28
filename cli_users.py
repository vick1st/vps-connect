#!/usr/bin/env python3
import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


# ── Terminal helpers ────────────────────────────────────────────────────────

def clear_screen():
    print("\033[2J\033[H", end="", flush=True)


def _enter_alt_screen():
    print("\033[?1049h\033[H", end="", flush=True)


def _exit_alt_screen():
    print("\033[?1049l", end="", flush=True)


def _ask(prompt, default=None):
    hint = f" [{default}]" if default else " [vazio=voltar]"
    value = input(f"{prompt}{hint}: ").strip()
    if not value:
        return default
    return value


def _pause():
    input("\n[ENTER para voltar]")


# ── Core helpers ────────────────────────────────────────────────────────────

def _check_root():
    if os.geteuid() != 0:
        print("Erro: este script requer privilégios de root.")
        print("Execute com: sudo python3 cli_users.py")
        sys.exit(1)


def _run(cmd: list) -> tuple:
    result = subprocess.run(cmd, capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    return result.returncode == 0, output


def _validate_name(name: str) -> bool:
    return bool(_NAME_RE.match(name))


def _user_exists(name: str) -> bool:
    ok, _ = _run(["id", name])
    return ok


def _group_exists(name: str) -> bool:
    ok, _ = _run(["getent", "group", name])
    return ok


def _list_system_users() -> list:
    users = []
    with open("/etc/passwd") as f:
        for line in f:
            parts = line.strip().split(":")
            if len(parts) < 7:
                continue
            name, _, uid, gid, _, home, shell = parts
            uid = int(uid)
            if uid < 1000 or name == "nobody":
                continue
            ok, groups_out = _run(["groups", name])
            groups = groups_out.split(":")[1].strip().split() if ok and ":" in groups_out else []
            users.append({"name": name, "uid": uid, "home": home, "shell": shell, "groups": groups})
    return users


def _list_system_groups() -> list:
    groups = []
    with open("/etc/group") as f:
        for line in f:
            parts = line.strip().split(":")
            if len(parts) < 4:
                continue
            name, _, gid, members_raw = parts
            gid = int(gid)
            if gid < 1000:
                continue
            members = [m for m in members_raw.split(",") if m]
            groups.append({"name": name, "gid": gid, "members": members})
    return groups


def _set_password(username: str, password: str) -> tuple:
    result = subprocess.run(
        ["chpasswd"],
        input=f"{username}:{password}",
        capture_output=True,
        text=True,
    )
    return result.returncode == 0, result.stderr.strip()


# ── Ações de usuário ────────────────────────────────────────────────────────

def action_add_user():
    name = _ask("Nome do usuário")
    if not name:
        return
    if not _validate_name(name):
        print(f"Erro: nome inválido '{name}'. Use apenas letras minúsculas, números, _ e -.")
        return
    if _user_exists(name):
        print(f"Erro: usuário '{name}' já existe.")
        return

    shell = _ask("Shell", default="/bin/bash")
    create_home = input("Criar diretório home? [S/n]: ").strip().lower()
    flags = ["-s", shell]
    if create_home != "n":
        flags.append("-m")

    define_pass = input("Definir senha agora? (s/N): ").strip().lower()
    password = None
    if define_pass == "s":
        password = getpass.getpass("Senha: ")
        if not password:
            print("Senha vazia. Usuário será criado sem senha definida.")
            password = None

    ok, msg = _run(["useradd"] + flags + [name])
    if not ok:
        print(f"Erro ao criar usuário: {msg}")
        return

    if password:
        ok, msg = _set_password(name, password)
        if not ok:
            print(f"Aviso: usuário criado mas senha não definida: {msg}")
        else:
            print("Senha definida.")

    print(f"Usuário '{name}' criado com sucesso.")


def action_remove_user():
    name = _ask("Nome do usuário")
    if not name:
        return
    if not _user_exists(name):
        print(f"Erro: usuário '{name}' não encontrado.")
        return

    remove_home = input(f"Remover diretório home de '{name}' também? (s/N): ").strip().lower()
    confirm = input(f"Confirmar remoção do usuário '{name}'? (s/N): ").strip().lower()
    if confirm != "s":
        print("Cancelado.")
        return

    flags = ["-r"] if remove_home == "s" else []
    ok, msg = _run(["userdel"] + flags + [name])
    if ok:
        print(f"Usuário '{name}' removido.")
    else:
        print(f"Erro: {msg}")


def action_set_password():
    name = _ask("Nome do usuário")
    if not name:
        return
    if not _user_exists(name):
        print(f"Erro: usuário '{name}' não encontrado.")
        return

    password = getpass.getpass("Nova senha: ")
    if not password:
        print("Senha vazia. Operação cancelada.")
        return
    confirm = getpass.getpass("Confirmar senha: ")
    if password != confirm:
        print("Erro: senhas não coincidem.")
        return

    ok, msg = _set_password(name, password)
    if ok:
        print(f"Senha de '{name}' atualizada.")
    else:
        print(f"Erro: {msg}")


def action_lock_unlock_user():
    name = _ask("Nome do usuário")
    if not name:
        return
    if not _user_exists(name):
        print(f"Erro: usuário '{name}' não encontrado.")
        return

    print("[1] Bloquear usuário")
    print("[2] Desbloquear usuário")
    choice = input("Escolha (1/2): ").strip()
    if choice == "1":
        ok, msg = _run(["usermod", "-L", name])
        print(f"Usuário '{name}' bloqueado." if ok else f"Erro: {msg}")
    elif choice == "2":
        ok, msg = _run(["usermod", "-U", name])
        print(f"Usuário '{name}' desbloqueado." if ok else f"Erro: {msg}")
    else:
        print("Opção inválida.")


def _is_user_locked(name: str) -> bool:
    ok, out = _run(["passwd", "-S", name])
    if not ok or len(out.split()) < 2:
        return False
    return out.split()[1] == "L"


def action_list_users():
    users = _list_system_users()
    if not users:
        print("Nenhum usuário do sistema encontrado.")
        return
    print(f"{'USUÁRIO':<20} {'UID':<6} {'STATUS':<12} {'SHELL':<20} GRUPOS")
    print("-" * 80)
    for u in users:
        groups = ", ".join(u["groups"]) if u["groups"] else "-"
        status = "BLOQUEADO" if _is_user_locked(u["name"]) else ""
        print(f"{u['name']:<20} {u['uid']:<6} {status:<12} {u['shell']:<20} {groups}")


def action_grant_sudo():
    name = _ask("Nome do usuário")
    if not name:
        return
    if not _user_exists(name):
        print(f"Erro: usuário '{name}' não encontrado.")
        return
    ok, out = _run(["groups", name])
    if ok and "sudo" in out.split():
        print(f"'{name}' já possui acesso sudo.")
        return
    ok, msg = _run(["usermod", "-aG", "sudo", name])
    print(f"'{name}' agora tem acesso sudo." if ok else f"Erro: {msg}")


def _authorized_keys_path(username: str):
    with open("/etc/passwd") as f:
        for line in f:
            parts = line.strip().split(":")
            if parts[0] == username and len(parts) >= 6:
                return Path(parts[5]) / ".ssh" / "authorized_keys"
    return Path(f"/home/{username}/.ssh/authorized_keys")


def _ensure_ssh_dir(username: str, keys_path: Path):
    ssh_dir = keys_path.parent
    ssh_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(ssh_dir, 0o700)
    if not keys_path.exists():
        keys_path.touch()
        os.chmod(keys_path, 0o600)
    result = subprocess.run(["id", "-u", username], capture_output=True, text=True)
    if result.returncode == 0:
        uid = int(result.stdout.strip())
        os.chown(ssh_dir, uid, -1)
        os.chown(keys_path, uid, -1)


_VALID_KEY_PREFIXES = ("ssh-rsa", "ssh-ed25519", "ssh-dss", "ecdsa-sha2-", "sk-ssh-")


def action_add_ssh_key(username: str):
    print("Cole a chave pública (ex: ssh-ed25519 AAAA... comentario)")
    print("ou informe o caminho de um arquivo .pub:\n")
    raw = input("> ").strip()
    if not raw:
        return

    if os.path.exists(os.path.expanduser(raw)):
        with open(os.path.expanduser(raw)) as f:
            key_line = f.read().strip()
    else:
        key_line = raw

    if not any(key_line.startswith(p) for p in _VALID_KEY_PREFIXES):
        print("Erro: formato de chave inválido.")
        return

    keys_path = _authorized_keys_path(username)
    _ensure_ssh_dir(username, keys_path)

    existing = keys_path.read_text().splitlines()
    if key_line in existing:
        print("Chave já existe em authorized_keys.")
        return

    with open(keys_path, "a") as f:
        f.write(key_line + "\n")
    print(f"Chave adicionada em {keys_path}")


def action_list_ssh_keys(username: str):
    keys_path = _authorized_keys_path(username)
    if not keys_path.exists():
        print(f"Nenhuma chave SSH encontrada para '{username}'.")
        return
    lines = [l for l in keys_path.read_text().splitlines() if l.strip()]
    if not lines:
        print(f"Nenhuma chave SSH encontrada para '{username}'.")
        return
    print(f"Chaves SSH de '{username}':\n")
    for i, line in enumerate(lines, 1):
        parts = line.split()
        label = parts[-1] if len(parts) >= 3 else "(sem comentário)"
        key_type = parts[0] if parts else "?"
        print(f"  [{i}] {key_type}  {label}")


def action_remove_ssh_key(username: str):
    keys_path = _authorized_keys_path(username)
    if not keys_path.exists():
        print(f"Nenhuma chave encontrada para '{username}'.")
        return
    lines = [l for l in keys_path.read_text().splitlines() if l.strip()]
    if not lines:
        print(f"Nenhuma chave encontrada para '{username}'.")
        return

    action_list_ssh_keys(username)
    raw = input("\nNúmero da chave para remover [vazio=cancelar]: ").strip()
    if not raw:
        return
    try:
        idx = int(raw) - 1
        if idx < 0 or idx >= len(lines):
            raise ValueError
    except ValueError:
        print("Número inválido.")
        return

    lines.pop(idx)
    keys_path.write_text("\n".join(lines) + ("\n" if lines else ""))
    print("Chave removida.")


def menu_ssh_keys(username: str):
    while True:
        clear_screen()
        print(f"=== Chaves SSH — {username} ===\n")
        print("[1] Adicionar chave")
        print("[2] Listar chaves")
        print("[3] Remover chave")
        print("[0] Voltar")
        print("-" * 40)

        choice = input("Escolha: ").strip()
        if choice == "0":
            break
        elif choice == "1":
            clear_screen()
            action_add_ssh_key(username)
            _pause()
        elif choice == "2":
            clear_screen()
            action_list_ssh_keys(username)
            _pause()
        elif choice == "3":
            clear_screen()
            action_remove_ssh_key(username)
            _pause()


# ── Ações de grupo ──────────────────────────────────────────────────────────

def action_add_group():
    name = _ask("Nome do grupo")
    if not name:
        return
    if not _validate_name(name):
        print(f"Erro: nome inválido '{name}'.")
        return
    if _group_exists(name):
        print(f"Erro: grupo '{name}' já existe.")
        return
    ok, msg = _run(["groupadd", name])
    print(f"Grupo '{name}' criado." if ok else f"Erro: {msg}")


def action_remove_group():
    name = _ask("Nome do grupo")
    if not name:
        return
    if not _group_exists(name):
        print(f"Erro: grupo '{name}' não encontrado.")
        return
    confirm = input(f"Confirmar remoção do grupo '{name}'? (s/N): ").strip().lower()
    if confirm != "s":
        print("Cancelado.")
        return
    ok, msg = _run(["groupdel", name])
    print(f"Grupo '{name}' removido." if ok else f"Erro: {msg}")


def action_add_to_group():
    user = _ask("Nome do usuário")
    if not user:
        return
    if not _user_exists(user):
        print(f"Erro: usuário '{user}' não encontrado.")
        return
    group = _ask("Nome do grupo")
    if not group:
        return
    if not _group_exists(group):
        print(f"Erro: grupo '{group}' não encontrado.")
        return
    ok, msg = _run(["usermod", "-aG", group, user])
    print(f"'{user}' adicionado ao grupo '{group}'." if ok else f"Erro: {msg}")


def action_remove_from_group():
    user = _ask("Nome do usuário")
    if not user:
        return
    if not _user_exists(user):
        print(f"Erro: usuário '{user}' não encontrado.")
        return
    group = _ask("Nome do grupo")
    if not group:
        return
    if not _group_exists(group):
        print(f"Erro: grupo '{group}' não encontrado.")
        return
    ok, msg = _run(["gpasswd", "-d", user, group])
    print(f"'{user}' removido do grupo '{group}'." if ok else f"Erro: {msg}")


def action_list_groups():
    groups = _list_system_groups()
    if not groups:
        print("Nenhum grupo do sistema encontrado.")
        return
    print(f"{'GRUPO':<20} {'GID':<6} MEMBROS")
    print("-" * 60)
    for g in groups:
        members = ", ".join(g["members"]) if g["members"] else "-"
        print(f"{g['name']:<20} {g['gid']:<6} {members}")


# ── Menus ───────────────────────────────────────────────────────────────────

def menu_usuarios():
    while True:
        clear_screen()
        print("=== Gerenciar Usuários ===\n")
        print("[1] Adicionar usuário")
        print("[2] Remover usuário")
        print("[3] Definir senha")
        print("[4] Bloquear / Desbloquear usuário")
        print("[5] Listar usuários")
        print("[6] Dar acesso sudo")
        print("[7] Gerenciar chaves SSH")
        print("[0] Voltar")
        print("-" * 40)

        choice = input("Escolha: ").strip()

        if choice == "0":
            break
        elif choice == "1":
            clear_screen()
            action_add_user()
            _pause()
        elif choice == "2":
            clear_screen()
            action_remove_user()
            _pause()
        elif choice == "3":
            clear_screen()
            action_set_password()
            _pause()
        elif choice == "4":
            clear_screen()
            action_lock_unlock_user()
            _pause()
        elif choice == "5":
            clear_screen()
            action_list_users()
            _pause()
        elif choice == "6":
            clear_screen()
            action_grant_sudo()
            _pause()
        elif choice == "7":
            clear_screen()
            username = _ask("Nome do usuário")
            if username and _user_exists(username):
                menu_ssh_keys(username)
            elif username:
                print(f"Usuário '{username}' não encontrado.")
                _pause()


def menu_grupos():
    while True:
        clear_screen()
        print("=== Gerenciar Grupos ===\n")
        print("[1] Criar grupo")
        print("[2] Remover grupo")
        print("[3] Adicionar usuário ao grupo")
        print("[4] Remover usuário do grupo")
        print("[5] Listar grupos")
        print("[0] Voltar")
        print("-" * 40)

        choice = input("Escolha: ").strip()

        if choice == "0":
            break
        elif choice == "1":
            clear_screen()
            action_add_group()
            _pause()
        elif choice == "2":
            clear_screen()
            action_remove_group()
            _pause()
        elif choice == "3":
            clear_screen()
            action_add_to_group()
            _pause()
        elif choice == "4":
            clear_screen()
            action_remove_from_group()
            _pause()
        elif choice == "5":
            clear_screen()
            action_list_groups()
            _pause()


def _check_deps():
    missing = []
    for cmd in ["useradd", "userdel", "usermod", "groupadd", "groupdel", "gpasswd", "chpasswd"]:
        if not shutil.which(cmd):
            missing.append(f"{cmd}  →  sudo apt install passwd")
    if missing:
        seen = set()
        print("Comandos ausentes no sistema:\n")
        for m in missing:
            cmd, fix = m.split("  →  ")
            if fix not in seen:
                print(f"  - {cmd}")
                seen.add(fix)
        print(f"\nInstale com: sudo apt install passwd")
        sys.exit(1)


def main():
    _check_root()
    _check_deps()

    if len(sys.argv) > 1:
        main_cli()
        return

    _enter_alt_screen()
    try:
        while True:
            clear_screen()
            print("=" * 50)
            print("      CLI Linux — Usuários e Grupos")
            print("=" * 50)
            print("\n[1] Gerenciar Usuários")
            print("[2] Gerenciar Grupos")
            print("[0] Sair")
            print("-" * 50)

            choice = input("Escolha: ").strip()

            if choice == "1":
                menu_usuarios()
            elif choice == "2":
                menu_grupos()
            elif choice == "0":
                break
    except KeyboardInterrupt:
        pass
    finally:
        _exit_alt_screen()


# ── CLI direta ──────────────────────────────────────────────────────────────

def main_cli():
    parser = argparse.ArgumentParser(description="Gerenciador de usuários e grupos Linux")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-user", help="Criar usuário")
    p.add_argument("name")
    p.add_argument("-s", "--shell", default="/bin/bash")
    p.add_argument("--no-home", action="store_true")

    p = sub.add_parser("remove-user", help="Remover usuário")
    p.add_argument("name")
    p.add_argument("-r", "--remove-home", action="store_true")

    p = sub.add_parser("set-password", help="Definir senha de usuário")
    p.add_argument("name")

    p = sub.add_parser("lock-user", help="Bloquear usuário")
    p.add_argument("name")

    p = sub.add_parser("unlock-user", help="Desbloquear usuário")
    p.add_argument("name")

    sub.add_parser("list-users", help="Listar usuários")

    p = sub.add_parser("add-group", help="Criar grupo")
    p.add_argument("name")

    p = sub.add_parser("remove-group", help="Remover grupo")
    p.add_argument("name")

    p = sub.add_parser("add-to-group", help="Adicionar usuário ao grupo")
    p.add_argument("user")
    p.add_argument("group")

    p = sub.add_parser("remove-from-group", help="Remover usuário do grupo")
    p.add_argument("user")
    p.add_argument("group")

    sub.add_parser("list-groups", help="Listar grupos")

    p = sub.add_parser("grant-sudo", help="Dar acesso sudo a um usuário")
    p.add_argument("name")

    p = sub.add_parser("add-ssh-key", help="Adicionar chave SSH a um usuário")
    p.add_argument("user")
    p.add_argument("key", help="Chave pública ou caminho para arquivo .pub")

    p = sub.add_parser("list-ssh-keys", help="Listar chaves SSH de um usuário")
    p.add_argument("user")

    p = sub.add_parser("remove-ssh-key", help="Remover chave SSH de um usuário")
    p.add_argument("user")
    p.add_argument("index", type=int, help="Número da chave (ver list-ssh-keys)")

    args = parser.parse_args()

    if args.command == "add-user":
        if not _validate_name(args.name):
            print(f"Erro: nome inválido '{args.name}'.")
            sys.exit(1)
        if _user_exists(args.name):
            print(f"Erro: usuário '{args.name}' já existe.")
            sys.exit(1)
        flags = ["-s", args.shell]
        if not args.no_home:
            flags.append("-m")
        ok, msg = _run(["useradd"] + flags + [args.name])
        print(f"Usuário '{args.name}' criado." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "remove-user":
        if not _user_exists(args.name):
            print(f"Erro: usuário '{args.name}' não encontrado.")
            sys.exit(1)
        flags = ["-r"] if args.remove_home else []
        ok, msg = _run(["userdel"] + flags + [args.name])
        print(f"Usuário '{args.name}' removido." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "set-password":
        if not _user_exists(args.name):
            print(f"Erro: usuário '{args.name}' não encontrado.")
            sys.exit(1)
        password = getpass.getpass(f"Nova senha para '{args.name}': ")
        ok, msg = _set_password(args.name, password)
        print(f"Senha de '{args.name}' atualizada." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "lock-user":
        ok, msg = _run(["usermod", "-L", args.name])
        print(f"Usuário '{args.name}' bloqueado." if ok else f"Erro: {msg}")

    elif args.command == "unlock-user":
        ok, msg = _run(["usermod", "-U", args.name])
        print(f"Usuário '{args.name}' desbloqueado." if ok else f"Erro: {msg}")

    elif args.command == "list-users":
        action_list_users()

    elif args.command == "add-group":
        if not _validate_name(args.name):
            print(f"Erro: nome inválido '{args.name}'.")
            sys.exit(1)
        ok, msg = _run(["groupadd", args.name])
        print(f"Grupo '{args.name}' criado." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "remove-group":
        if not _group_exists(args.name):
            print(f"Erro: grupo '{args.name}' não encontrado.")
            sys.exit(1)
        ok, msg = _run(["groupdel", args.name])
        print(f"Grupo '{args.name}' removido." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "add-to-group":
        if not _user_exists(args.user):
            print(f"Erro: usuário '{args.user}' não encontrado.")
            sys.exit(1)
        if not _group_exists(args.group):
            print(f"Erro: grupo '{args.group}' não encontrado.")
            sys.exit(1)
        ok, msg = _run(["usermod", "-aG", args.group, args.user])
        print(f"'{args.user}' adicionado ao grupo '{args.group}'." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "remove-from-group":
        ok, msg = _run(["gpasswd", "-d", args.user, args.group])
        print(f"'{args.user}' removido do grupo '{args.group}'." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "list-groups":
        action_list_groups()

    elif args.command == "grant-sudo":
        if not _user_exists(args.name):
            print(f"Erro: usuário '{args.name}' não encontrado.")
            sys.exit(1)
        ok, msg = _run(["usermod", "-aG", "sudo", args.name])
        print(f"'{args.name}' agora tem acesso sudo." if ok else f"Erro: {msg}")
        if not ok:
            sys.exit(1)

    elif args.command == "add-ssh-key":
        if not _user_exists(args.user):
            print(f"Erro: usuário '{args.user}' não encontrado.")
            sys.exit(1)
        raw = args.key
        if os.path.exists(os.path.expanduser(raw)):
            with open(os.path.expanduser(raw)) as f:
                key_line = f.read().strip()
        else:
            key_line = raw
        if not any(key_line.startswith(p) for p in _VALID_KEY_PREFIXES):
            print("Erro: formato de chave inválido.")
            sys.exit(1)
        keys_path = _authorized_keys_path(args.user)
        _ensure_ssh_dir(args.user, keys_path)
        with open(keys_path, "a") as f:
            f.write(key_line + "\n")
        print(f"Chave adicionada em {keys_path}")

    elif args.command == "list-ssh-keys":
        action_list_ssh_keys(args.user)

    elif args.command == "remove-ssh-key":
        keys_path = _authorized_keys_path(args.user)
        if not keys_path.exists():
            print(f"Nenhuma chave encontrada para '{args.user}'.")
            sys.exit(1)
        lines = [l for l in keys_path.read_text().splitlines() if l.strip()]
        idx = args.index - 1
        if idx < 0 or idx >= len(lines):
            print(f"Índice inválido. Use list-ssh-keys para ver os números.")
            sys.exit(1)
        lines.pop(idx)
        keys_path.write_text("\n".join(lines) + ("\n" if lines else ""))
        print("Chave removida.")


if __name__ == "__main__":
    main()
