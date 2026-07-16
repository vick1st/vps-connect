# VPS Connect — Kit de Ferramentas para VPS

Dois scripts Python para gerenciar servidores VPS via terminal:

| Script         | O que faz                                 | Onde rodar                |
| -------------- | ----------------------------------------- | ------------------------- |
| `cli_vps.py`   | Salva e conecta em servidores VPS via SSH | Sua máquina local         |
| `cli_users.py` | Cria e gerencia usuários e grupos Linux   | Dentro da VPS (como root) |

---

## Instalação

### Na sua máquina local

\*\*1. Instale as dependências Py

```bash
pip install -r requirements.txt
```

**2. Instale o sshpass** (necessário apenas para conexões com senha):

```bash
sudo apt install sshpass
```

> Se preferir usar chave SSH (recomendado), o `sshpass` não é necessário.

---

## cli_vps.py — Conectar na VPS

### Como usar

```bash
python3 cli_vps.py
```

Abre um menu interativo:

```
[1] Adicionar novo perfil
[2] Listar perfis
[3] Conectar a uma VPS
[4] Remover perfil
[5] Editar perfil
[6] Criar túnel (encaminhar porta)
[0] Sair
```

### Adicionar uma VPS

Escolha `[1]` e preencha os dados:

- **Nome do perfil** — apelido para identificar a VPS (ex: `meu-servidor`)
- **Usuário SSH** — geralmente `root` ou seu usuário
- **Host/IP** — endereço da VPS (ex: `192.168.1.10`)
- **Porta** — padrão é `22`, pressione Enter para manter
- **Tipo de autenticação** — chave SSH ou senha

> Pressione **Enter em branco** em qualquer campo para cancelar e voltar ao menu.

### Tipos de autenticação

**Chave SSH** (recomendado)

- Mais seguro, não precisa digitar senha toda vez
- O script detecta automaticamente sua chave em `~/.ssh/id_ed25519` ou `~/.ssh/id_rsa`

**Senha**

- A senha é salva com segurança no **cofre do sistema operacional** (GNOME Keyring no Linux, Keychain no macOS)
- Nunca é escrita em disco em texto simples
- Na próxima conexão, não precisa digitar de novo

### Editar um perfil

Escolha `[5]` para alterar os dados de uma VPS já salva. Os valores atuais aparecem como padrão — pressione Enter para manter.

### Usar via linha de comando (sem menu)

```bash
# Adicionar perfil com chave SSH
python3 cli_vps.py add meu-servidor root 192.168.1.10 -t key

# Adicionar perfil com senha
python3 cli_vps.py add meu-servidor root 192.168.1.10 -t pass

# Listar perfis salvos
python3 cli_vps.py list

# Conectar diretamente
python3 cli_vps.py connect meu-servidor

# Editar perfil (só os campos informados são alterados)
python3 cli_vps.py edit meu-servidor --host 10.0.0.2
python3 cli_vps.py edit meu-servidor --user admin --port 2222

# Remover perfil
python3 cli_vps.py remove meu-servidor

# Encaminhar porta local 3000 para a porta 3000 da própria VPS
python3 cli_vps.py tunnel meu-servidor 3000

# Encaminhar porta local 3000 para a porta 8080 da VPS
python3 cli_vps.py tunnel meu-servidor 3000 8080

# Encaminhar para um serviço de terceiros visto a partir da VPS (ex: um banco interno)
python3 cli_vps.py tunnel meu-servidor 5432 5432 --remote-host db.interno.local
```

Equivale a `ssh -N -L 3000:localhost:3000 usuario@ip -p porta`, mas usa o perfil salvo — nunca precisa digitar ou ver o IP da VPS. Deixe o comando rodando (Ctrl+C encerra) e acesse `localhost:3000` na sua máquina para falar com a aplicação rodando na VPS.

### Primeira conexão em um servidor novo

Na primeira vez que conectar em um servidor, o script exibe a **impressão digital** (fingerprint) da chave do servidor:

```
Host desconhecido: 192.168.1.10
Tipo de chave  : ssh-ed25519
Fingerprint    : SHA256:abc123...

Confiar neste host e salvar em known_hosts? (s/N):
```

Isso protege contra ataques de interceptação. Confirme apenas se reconhecer o servidor.

---

## cli_users.py — Gerenciar usuários na VPS

> Este script roda **dentro da VPS**, após você ter se conectado.

### Como usar

```bash
sudo python3 cli_users.py
```

Abre um menu interativo:

```
[1] Gerenciar Usuários
[2] Gerenciar Grupos
[0] Sair
```

### Gerenciar Usuários

| Opção                  | O que faz                                                  |
| ---------------------- | ---------------------------------------------------------- |
| Adicionar usuário      | Cria um novo usuário no sistema                            |
| Remover usuário        | Deleta o usuário (e opcionalmente os arquivos dele)        |
| Definir senha          | Troca a senha de um usuário                                |
| Bloquear / Desbloquear | Impede ou permite o login do usuário                       |
| Listar usuários        | Mostra todos os usuários, incluindo quais estão bloqueados |
| Dar acesso sudo        | Permite que o usuário execute comandos como administrador  |
| Gerenciar chaves SSH   | Adiciona, lista ou remove chaves SSH do usuário            |

### Gerenciar Grupos

| Opção              | O que faz                            |
| ------------------ | ------------------------------------ |
| Criar grupo        | Cria um novo grupo                   |
| Remover grupo      | Deleta o grupo                       |
| Adicionar ao grupo | Coloca um usuário dentro de um grupo |
| Remover do grupo   | Tira um usuário de um grupo          |
| Listar grupos      | Mostra todos os grupos do sistema    |

### Usar via linha de comando (sem menu)

```bash
# Criar usuário
sudo python3 cli_users.py add-user joao

# Definir senha (pede de forma segura, sem aparecer no terminal)
sudo python3 cli_users.py set-password joao

# Dar acesso sudo ao usuário
sudo python3 cli_users.py grant-sudo joao

# Criar grupo
sudo python3 cli_users.py add-group desenvolvedores

# Adicionar usuário ao grupo
sudo python3 cli_users.py add-to-group joao desenvolvedores

# Bloquear usuário (impedir login)
sudo python3 cli_users.py lock-user joao

# Listar todos os usuários (mostra status BLOQUEADO se aplicável)
sudo python3 cli_users.py list-users

# Listar todos os grupos
sudo python3 cli_users.py list-groups

# Remover usuário e seus arquivos
sudo python3 cli_users.py remove-user joao --remove-home

# Gerenciar chaves SSH de um usuário
sudo python3 cli_users.py add-ssh-key joao ~/.ssh/id_ed25519.pub
sudo python3 cli_users.py list-ssh-keys joao
sudo python3 cli_users.py remove-ssh-key joao 1
```

---

## Fluxo típico de uso

```
# 1. Na sua máquina — abre o menu para conectar
python3 cli_vps.py

# 2. Escolhe [3] Conectar → seleciona a VPS → terminal SSH abre

# 3. Já dentro da VPS — gerencia usuários
sudo python3 cli_users.py
```

---

## Onde os dados são salvos

| Dado                  | Onde fica                      | Proteção                   |
| --------------------- | ------------------------------ | -------------------------- |
| Perfis de VPS         | `~/.config/cli_vps/config.ini` | Permissão 600 (só você lê) |
| Senhas de VPS         | Cofre do sistema operacional   | Criptografado pelo SO      |
| Chaves SSH conhecidas | `~/.ssh/known_hosts`           | Padrão do SSH              |
