#!/usr/bin/env python3
import argparse
import base64
import configparser
import hashlib
import os
import shutil
import sys
import paramiko
import keyring
from pathlib import Path
import paramiko.ssh_exception
import getpass

KEYRING_SERVICE = "cli_vps"

CONFIG_FILE = Path.home() / ".config" / "cli_vps" / "config.ini"
SSH_DIR = Path.home() / ".ssh"
KNOWN_HOSTS_FILE = SSH_DIR / "known_hosts"


def clear_screen():
    print("\033[2J\033[H", end="", flush=True)


def _enter_alt_screen():
    print("\033[?1049h\033[H", end="", flush=True)


def _exit_alt_screen():
    print("\033[?1049l", end="", flush=True)


def _ask(prompt, default=None):
    """Input cancelável — Enter vazio retorna None (cancela) ou default se fornecido."""
    hint = f" [{default}]" if default else " [vazio=voltar]"
    value = input(f"{prompt}{hint}: ").strip()
    if not value:
        return default
    return value


def ensure_config_dir():
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text("[vps]\n")
        os.chmod(CONFIG_FILE, 0o600)


def load_config():
    ensure_config_dir()
    config = configparser.ConfigParser()
    config.read(CONFIG_FILE)
    return config


def save_config(config):
    with open(CONFIG_FILE, "w") as f:
        config.write(f)
    os.chmod(CONFIG_FILE, 0o600)


def detect_and_migrate():
    config = load_config()
    migrated = []

    for name, value in config["vps"].items():
        parts = value.split("|")

        if len(parts) == 2:
            user_host_port, key_path = parts

            if "@" in user_host_port and ":" in user_host_port:
                migrated.append(name)
                config["vps"][name] = f"{user_host_port}|key|{key_path}"
                print(f"  - '{name}': migrado para formato novo (chave SSH)")

    if migrated:
        save_config(config)
        print(f"\nMigração concluída: {len(migrated)} perfil(is) migrado(s).")

    return len(migrated) > 0


def find_default_key():
    for key_name in ["id_ed25519", "id_rsa"]:
        key_path = SSH_DIR / key_name
        if key_path.exists():
            return str(key_path)
    return str(SSH_DIR / "id_rsa")


def _load_private_key(path):
    """Tenta carregar chave privada em todos os formatos suportados."""
    for key_class in [paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey, paramiko.DSSKey]:
        try:
            return key_class.from_private_key_file(path)
        except (paramiko.SSHException, ValueError):
            continue
    raise ValueError(f"Formato de chave não suportado: {path}")


def _key_fingerprint(key):
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).rstrip(b"=").decode()


class _FirstConnectionPolicy(paramiko.MissingHostKeyPolicy):
    """Exibe fingerprint e pede confirmação do usuário na primeira conexão."""

    def missing_host_key(self, client, hostname, key):
        fingerprint = _key_fingerprint(key)
        print(f"\nHost desconhecido: {hostname}")
        print(f"Tipo de chave  : {key.get_name()}")
        print(f"Fingerprint    : {fingerprint}")

        # WARNING: This prompt prevents MITM — do not bypass.
        choice = input("Confiar neste host e salvar em known_hosts? (s/N): ").strip().lower()
        if choice != "s":
            raise paramiko.SSHException(f"Conexão recusada: host não confiável ({hostname})")

        KNOWN_HOSTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        client.get_host_keys().add(hostname, key.get_name(), key)
        client.get_host_keys().save(str(KNOWN_HOSTS_FILE))
        print(f"Host salvo em {KNOWN_HOSTS_FILE}")


def _make_ssh_client():
    client = paramiko.SSHClient()
    if KNOWN_HOSTS_FILE.exists():
        client.load_host_keys(str(KNOWN_HOSTS_FILE))
    client.load_system_host_keys()
    client.set_missing_host_key_policy(_FirstConnectionPolicy())
    return client


def test_connection(user, host, port, auth_type, credential):
    print(f"  Testando conexão a {host}:{port}...")
    print("  (Timeout: 10 segundos)")

    client = None
    try:
        client = _make_ssh_client()

        connect_kwargs = dict(hostname=host, port=port, username=user, timeout=10)
        if auth_type == "key":
            connect_kwargs["pkey"] = _load_private_key(credential)
        else:
            connect_kwargs["password"] = credential

        client.connect(**connect_kwargs)
        client.close()
        return True, "Conexão OK!"

    except paramiko.ssh_exception.AuthenticationException:
        if client:
            client.close()
        return False, "Falha na autenticação. Verifique as credenciais."
    except paramiko.ssh_exception.NoValidConnectionsError as e:
        if client:
            client.close()
        return False, f"Erro de conexão: {e}"
    except OSError as e:
        if client:
            client.close()
        return False, f"Erro de rede: {e}"
    except Exception as e:
        if client:
            client.close()
        return False, f"Erro: {e}"


def print_header():
    print("\n" + "=" * 50)
    print("         CLI VPS - Gerenciador de Conexões")
    print("=" * 50)


def print_menu():
    print("\n[1] Adicionar novo perfil")
    print("[2] Listar perfis")
    print("[3] Conectar a uma VPS")
    print("[4] Remover perfil")
    print("[5] Editar perfil")
    print("[6] Criar túnel (encaminhar porta)")
    print("[0] Sair")
    print("-" * 50)


def add_profile():
    clear_screen()
    print("--- Adicionar Novo Perfil ---\n")

    name = _ask("Nome do perfil")
    if not name:
        return

    config = load_config()
    if name in config["vps"]:
        print(f"Erro: Perfil '{name}' já existe.")
        return

    user = _ask("Usuário SSH")
    if not user:
        return

    host = _ask("Host/IP da VPS")
    if not host:
        return

    port_raw = _ask("Porta SSH", default="22")
    port = int(port_raw) if port_raw else 22

    print("\nTipo de autenticação:")
    print("[1] Chave SSH")
    print("[2] Senha")
    print("[0] Voltar")
    auth_choice = input("Escolha (1/2): ").strip()

    if auth_choice == "0":
        return

    if auth_choice == "2":
        auth_type = "pass"
        password = getpass.getpass("Senha: ")
        if not password:
            print("Erro: Senha não pode ser vazia.")
            return
        credential = ""

        test_choice = input("\nTestar conexão antes de salvar? (s/N): ").strip().lower()
        if test_choice == "s":
            success, message = test_connection(user, host, port, auth_type, password)
            print(f"  {message}")
            if not success:
                save_anyway = input("Salvar perfil mesmo assim? (s/N): ").strip().lower()
                if save_anyway != "s":
                    print("Perfil não salvo.")
                    return

        keyring.set_password(KEYRING_SERVICE, name, password)
        print("Senha salva no keyring do sistema.")
    else:
        auth_type = "key"
        default_key = find_default_key()
        key_path = input(f"Caminho da chave SSH (padrão: {default_key}): ").strip()
        if not key_path:
            key_path = default_key

        key_path = os.path.expanduser(key_path)
        if not os.path.exists(key_path):
            print(f"Erro: Arquivo de chave não encontrado: {key_path}")
            return
        credential = key_path

        test_choice = input("\nTestar conexão antes de salvar? (s/N): ").strip().lower()
        if test_choice == "s":
            success, message = test_connection(user, host, port, auth_type, credential)
            print(f"  {message}")
            if not success:
                save_anyway = input("Salvar perfil mesmo assim? (s/N): ").strip().lower()
                if save_anyway != "s":
                    print("Perfil não salvo.")
                    return

    config["vps"][name] = f"{user}@{host}:{port}|{auth_type}|{credential}"
    save_config(config)
    print(f"\nPerfil '{name}' adicionado com sucesso!")


def list_profiles():
    clear_screen()
    print("--- Lista de Perfis ---\n")
    config = load_config()

    if not config["vps"]:
        print("Nenhum perfil encontrado.")
        return

    print("-" * 50)
    for i, (name, value) in enumerate(config["vps"].items(), 1):
        parts = value.split("|")
        if len(parts) == 3:
            user_host_port, auth_type, credential = parts
        else:
            user_host_port, credential = parts
            auth_type = "key"

        user, host_port = user_host_port.split("@")
        host, port = host_port.split(":")

        if auth_type == "key":
            auth_label = "Chave SSH"
        elif keyring.get_password(KEYRING_SERVICE, name):
            auth_label = "Senha (keyring)"
        else:
            auth_label = "Senha (solicitada na conexão)"

        print(f"[{i}] {name}")
        print(f"    Auth: {auth_label}")
        print(f"    {user}@{host}:{port}")
        if auth_type == "key":
            print(f"    Chave: {credential}")
        print("-" * 50)


def select_profile():
    clear_screen()
    config = load_config()
    if not config["vps"]:
        print("Nenhum perfil encontrado.")
        return None

    print("--- Selecionar VPS ---\n")
    names = list(config["vps"].keys())
    for i, name in enumerate(names, 1):
        print(f"[{i}] {name}")
    print("[0] Voltar")

    try:
        choice = int(input("\nEscolha: "))
        if choice == 0:
            return None
        return names[choice - 1]
    except (ValueError, IndexError):
        print("Opção inválida.")
        return None


def connect_vps(name=None):
    if not name:
        name = select_profile()
        if not name:
            return

    config = load_config()
    if name not in config["vps"]:
        print(f"Erro: Perfil '{name}' não encontrado.")
        return

    parts = config["vps"][name].split("|")
    if len(parts) == 3:
        user_host_port, auth_type, credential = parts
    else:
        user_host_port, credential = parts
        auth_type = "key"

    user, host_port = user_host_port.split("@")
    host, port = host_port.split(":")
    port = int(port)

    if auth_type == "key":
        key_path = os.path.expanduser(credential)
        if not os.path.exists(key_path):
            print(f"Erro: Arquivo de chave não encontrado: {key_path}")
            return
        _ssh_exec(user, host, port, key_path=key_path)
    else:
        password = keyring.get_password(KEYRING_SERVICE, name) or getpass.getpass("Senha: ")
        _ssh_exec(user, host, port, password=password)


def _ssh_exec(user, host, port, key_path=None, password=None):
    """Substitui o processo atual pelo ssh nativo — TTY real, sem relay."""
    ssh_args = ["ssh", f"{user}@{host}", "-p", str(port)]
    if key_path:
        ssh_args += ["-i", key_path]
        os.execvp("ssh", ssh_args)
    else:
        sshpass = shutil.which("sshpass")
        if not sshpass:
            print("Erro: sshpass não encontrado. Instale com: sudo apt install sshpass")
            input("[ENTER para voltar]")
            return
        env = os.environ.copy()
        env["SSHPASS"] = password
        os.execvpe("sshpass", ["sshpass", "-e"] + ssh_args, env)


def tunnel_vps(name=None, local_port=None, remote_port=None, remote_host="localhost"):
    if not name:
        name = select_profile()
        if not name:
            return

    config = load_config()
    if name not in config["vps"]:
        print(f"Erro: Perfil '{name}' não encontrado.")
        return

    if not local_port:
        local_port = _ask("Porta local")
        if not local_port:
            return
    if not remote_port:
        remote_port = _ask("Porta remota", default=str(local_port))

    parts = config["vps"][name].split("|")
    if len(parts) == 3:
        user_host_port, auth_type, credential = parts
    else:
        user_host_port, credential = parts
        auth_type = "key"

    user, host_port = user_host_port.split("@")
    host, port = host_port.split(":")
    port = int(port)

    print(f"\nTúnel: localhost:{local_port} -> {remote_host}:{remote_port} (via {name})")
    print("Pressione Ctrl+C para encerrar.\n")

    if auth_type == "key":
        key_path = os.path.expanduser(credential)
        if not os.path.exists(key_path):
            print(f"Erro: Arquivo de chave não encontrado: {key_path}")
            return
        _ssh_tunnel_exec(user, host, port, local_port, remote_port, remote_host, key_path=key_path)
    else:
        password = keyring.get_password(KEYRING_SERVICE, name) or getpass.getpass("Senha: ")
        _ssh_tunnel_exec(user, host, port, local_port, remote_port, remote_host, password=password)


def _ssh_tunnel_exec(user, host, port, local_port, remote_port, remote_host, key_path=None, password=None):
    """Substitui o processo atual por 'ssh -N -L' — encaminhamento de porta local."""
    forward = f"{local_port}:{remote_host}:{remote_port}"
    ssh_args = ["ssh", "-N", "-L", forward, f"{user}@{host}", "-p", str(port)]
    if key_path:
        ssh_args += ["-i", key_path]
        os.execvp("ssh", ssh_args)
    else:
        sshpass = shutil.which("sshpass")
        if not sshpass:
            print("Erro: sshpass não encontrado. Instale com: sudo apt install sshpass")
            input("[ENTER para voltar]")
            return
        env = os.environ.copy()
        env["SSHPASS"] = password
        os.execvpe("sshpass", ["sshpass", "-e"] + ssh_args, env)


def edit_profile():
    name = select_profile()
    if not name:
        return

    config = load_config()
    value = config["vps"][name]
    parts = value.split("|")
    if len(parts) == 3:
        user_host_port, auth_type, credential = parts
    else:
        user_host_port, credential = parts
        auth_type = "key"

    user, host_port = user_host_port.split("@")
    host, port = host_port.split(":")

    clear_screen()
    print(f"--- Editar Perfil: {name} ---\n")
    print("Pressione Enter para manter o valor atual.\n")

    new_user = _ask("Usuário SSH", default=user)
    new_host = _ask("Host/IP da VPS", default=host)
    new_port = _ask("Porta SSH", default=port)

    new_credential = credential
    if auth_type == "key":
        new_key = _ask("Caminho da chave SSH", default=credential)
        if new_key and not os.path.exists(os.path.expanduser(new_key)):
            print(f"Erro: chave não encontrada: {new_key}")
            return
        new_credential = os.path.expanduser(new_key) if new_key else credential
    else:
        change_pass = input("Alterar senha? (s/N): ").strip().lower()
        if change_pass == "s":
            new_pass = getpass.getpass("Nova senha: ")
            if new_pass:
                keyring.set_password(KEYRING_SERVICE, name, new_pass)
                print("Senha atualizada no keyring.")

    config["vps"][name] = f"{new_user}@{new_host}:{new_port}|{auth_type}|{new_credential}"
    save_config(config)
    print(f"\nPerfil '{name}' atualizado.")


def remove_profile():
    name = select_profile()
    if not name:
        return

    confirm = input(f"Confirmar remoção de '{name}'? (s/n): ").strip().lower()
    if confirm != "s":
        print("Remoção cancelada.")
        return

    config = load_config()
    del config["vps"][name]
    save_config(config)
    try:
        keyring.delete_password(KEYRING_SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass
    print(f"Perfil '{name}' removido.")


def _check_deps():
    import importlib.util
    missing = []
    warnings = []

    if importlib.util.find_spec("paramiko") is None:
        missing.append("paramiko  →  pip install paramiko")

    if importlib.util.find_spec("keyring") is None:
        missing.append("keyring   →  pip install keyring")

    if not shutil.which("ssh"):
        missing.append("ssh       →  sudo apt install openssh-client")

    if not shutil.which("sshpass"):
        warnings.append("sshpass não encontrado — auth por senha não funcionará.\n  Instale com: sudo apt install sshpass")

    if missing:
        print("Dependências ausentes:\n")
        for m in missing:
            print(f"  - {m}")
        print("\nInstale e tente novamente.")
        sys.exit(1)

    for w in warnings:
        print(f"Aviso: {w}")


def main():
    _check_deps()
    detect_and_migrate()

    if len(sys.argv) > 1:
        main_cli()
        return

    _enter_alt_screen()
    try:
        while True:
            clear_screen()
            print_header()
            print_menu()

            choice = input("Escolha: ").strip()

            if choice == "1":
                add_profile()
            elif choice == "2":
                list_profiles()
                input("\n[ENTER para voltar]")
            elif choice == "3":
                connect_vps()
            elif choice == "4":
                remove_profile()
            elif choice == "5":
                edit_profile()
            elif choice == "6":
                tunnel_vps()
            elif choice == "0":
                break
    except KeyboardInterrupt:
        pass
    finally:
        _exit_alt_screen()


def main_cli():
    parser = argparse.ArgumentParser(description="CLI para gerenciar conexões VPS")
    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser("add", help="Adicionar um novo perfil de VPS")
    add_parser.add_argument("name", help="Nome do perfil")
    add_parser.add_argument("user", help="Usuário SSH")
    add_parser.add_argument("host", help="Host/IP da VPS")
    add_parser.add_argument("-p", "--port", default=22, type=int, help="Porta SSH (padrão: 22)")
    add_parser.add_argument("-t", "--type", choices=["key", "pass"], default="key", help="Tipo de autenticação")
    add_parser.add_argument("-k", "--key", help="Caminho da chave SSH privada")

    subparsers.add_parser("list", help="Listar todos os perfis")

    remove_parser = subparsers.add_parser("remove", help="Remover um perfil")
    remove_parser.add_argument("name", help="Nome do perfil")

    connect_parser = subparsers.add_parser("connect", help="Conectar a uma VPS")
    connect_parser.add_argument("name", help="Nome do perfil")

    edit_parser = subparsers.add_parser("edit", help="Editar um perfil existente")
    edit_parser.add_argument("name", help="Nome do perfil")
    edit_parser.add_argument("--user", help="Novo usuário SSH")
    edit_parser.add_argument("--host", help="Novo host/IP")
    edit_parser.add_argument("-p", "--port", type=int, help="Nova porta SSH")
    edit_parser.add_argument("-k", "--key", help="Novo caminho da chave SSH")

    tunnel_parser = subparsers.add_parser("tunnel", help="Encaminhar porta local para a VPS (port forward)")
    tunnel_parser.add_argument("name", help="Nome do perfil")
    tunnel_parser.add_argument("local_port", type=int, help="Porta local")
    tunnel_parser.add_argument("remote_port", type=int, nargs="?", help="Porta remota (padrão: igual à local)")
    tunnel_parser.add_argument("--remote-host", default="localhost", help="Host remoto visto a partir da VPS (padrão: localhost)")

    args = parser.parse_args()

    if args.command == "add":
        config = load_config()

        auth_type = args.type
        if auth_type == "key":
            default_key = find_default_key()
            credential = args.key or default_key
        else:
            credential = ""
            print("Nota: a senha NÃO é armazenada. Será solicitada a cada conexão.")

        config["vps"][args.name] = f"{args.user}@{args.host}:{args.port}|{auth_type}|{credential}"
        save_config(config)
        print(f"Perfil '{args.name}' adicionado.")

    elif args.command == "list":
        list_profiles()

    elif args.command == "remove":
        config = load_config()
        if args.name in config["vps"]:
            del config["vps"][args.name]
            save_config(config)
            print(f"Perfil '{args.name}' removido.")
        else:
            print(f"Perfil '{args.name}' não encontrado.")

    elif args.command == "connect":
        connect_vps(args.name)

    elif args.command == "edit":
        config = load_config()
        if args.name not in config["vps"]:
            print(f"Perfil '{args.name}' não encontrado.")
            sys.exit(1)
        value = config["vps"][args.name]
        parts = value.split("|")
        user_host_port, auth_type, credential = parts if len(parts) == 3 else (parts[0], "key", parts[1])
        user, host_port = user_host_port.split("@")
        host, port = host_port.split(":")
        new_user = args.user or user
        new_host = args.host or host
        new_port = str(args.port) if args.port else port
        new_credential = os.path.expanduser(args.key) if args.key else credential
        config["vps"][args.name] = f"{new_user}@{new_host}:{new_port}|{auth_type}|{new_credential}"
        save_config(config)
        print(f"Perfil '{args.name}' atualizado.")

    elif args.command == "tunnel":
        remote_port = args.remote_port or args.local_port
        tunnel_vps(args.name, args.local_port, remote_port, args.remote_host)


if __name__ == "__main__":
    main()
