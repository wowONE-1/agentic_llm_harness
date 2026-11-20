# Клиент на Mac, сервер в Ubuntu-ВМ

Для ЧП2 подходит ВМ на том же Mac. VPS нужен только если хочется разместить
сервер вне ноутбука. Ниже ручной стенд для одной сессии. На Mac работают CLI и
SFTP-экспорт тестовой папки, в Ubuntu работают SSHFS, Docker, gateway и sandbox.
Клиент инициирует SSH-соединение. Публичный IP и входящий SSH на Mac не требуются.

## 1. Создать ВМ и два ключа

На Mac, в терминале из корня репозитория, выполнить один раз для новой ВМ.
Первый ключ нужен Mac для входа в ВМ. Второй ключ создаётся в ВМ для доступа к
тестовому экспорту Mac. В обоих направлениях передаётся только публичный ключ.
[Установка Multipass](https://formulae.brew.sh/cask/multipass) · [Создание ВМ](https://canonical.com/multipass/docs/latest/reference/command-line-interface/launch/)

```sh
brew install --cask multipass
brew install rclone
multipass launch 24.04 --name cp2 --cpus 2 --memory 4G --disk 20G
mkdir -p ~/.ssh
ssh-keygen -t ed25519 -f ~/.ssh/cp2-vm
multipass exec cp2 -- tee -a /home/ubuntu/.ssh/authorized_keys < ~/.ssh/cp2-vm.pub
multipass exec cp2 -- ssh-keygen -q -t ed25519 -N '' -f /home/ubuntu/.ssh/cp2-files
multipass transfer cp2:/home/ubuntu/.ssh/cp2-files.pub ~/.ssh/cp2-files.pub
multipass info cp2
```

В той же вкладке скопировать текущие исходники сервера. Рабочая папка для агента
будет подключена отдельно на шаге 3. Локальный файл `.env` для демо не нужен,
Compose использует mock и демонстрационные токены.

```sh
multipass exec cp2 -- mkdir -p /home/ubuntu/runtime-demo
tar -cf - Dockerfile .dockerignore compose.yaml runtime baf |
  multipass exec cp2 -- tar -xf - -C /home/ubuntu/runtime-demo
multipass exec cp2 -- sudo apt-get update
multipass exec cp2 -- sudo apt-get install -y sshfs docker.io docker-compose-v2
multipass exec cp2 -- sudo systemctl enable --now docker
multipass exec cp2 -- sudo docker compose version
```

## 2. Открыть папку и туннель

Если `cp2` уже настроена по прежней инструкции, перед следующим запуском
обнови исходники в ВМ. На Mac из корня репозитория выполни команду передачи
из шага 1 (`tar ... | multipass exec ...`). Ключи и пакеты достаточно установить один раз.

**Вкладка 1, Mac.** Создать новую папку только для демо и оставить SFTP-сервер
запущенным. Rclone слушает loopback и принимает ключ, созданный в ВМ.
Проверки защиты служебных файлов для экспорта произвольного репозитория ещё
предстоит реализовать. [SFTP-сервер rclone](https://rclone.org/commands/rclone_serve_sftp/)

```sh
mkdir -m 700 ~/cp2-demo-work
rclone serve sftp ~/cp2-demo-work --addr 127.0.0.1:2022 \
  --authorized-keys ~/.ssh/cp2-files.pub --dir-cache-time 1s
```

**Вкладка 2, Mac.** Подставить IPv4 из `multipass info cp2`. Одна команда
открывает два канала и остаётся запущенной. Порт 18080 на Mac ведёт к gateway
в ВМ. Порт 22022 в ВМ ведёт к SFTP на Mac. При первом подключении отпечаток
ключа ВМ можно сверить через
`multipass exec cp2 -- ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
[Параметры OpenSSH](https://man.openbsd.org/ssh.1)

```sh
VM_IP=ВСТАВЬ_IP_ВМ
ssh -NT -i ~/.ssh/cp2-vm -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:18080:127.0.0.1:8000 \
  -R 127.0.0.1:22022:127.0.0.1:2022 ubuntu@"$VM_IP"
```

## 3. Подключить папку в Ubuntu и запустить сервер

**Вкладка 3, Mac.** Войти командой `multipass shell cp2`. Дальше команды в
этой вкладке выполняются **в Ubuntu**. Выполнить `sudoedit /etc/fuse.conf` и
раскомментировать строку `user_allow_other`, чтобы UID 10001 в sandbox мог
пользоваться mount. Флаг `default_permissions` включает проверку прав Linux.
Первое знакомство с SFTP-ключом rclone можно выполнить через интерактивный
`sftp`, командой `bye` выйти обратно в Ubuntu. [SSHFS](https://github.com/libfuse/sshfs)

```sh
sftp -i ~/.ssh/cp2-files -P 22022 demo@127.0.0.1
mkdir -p ~/cp2-mount
sshfs demo@127.0.0.1:/ ~/cp2-mount -p 22022 \
  -o IdentityFile=/home/ubuntu/.ssh/cp2-files,IdentitiesOnly=yes \
  -o allow_other,default_permissions,uid=10001,gid=10001,umask=0077 \
  -o ServerAliveInterval=5,ServerAliveCountMax=2
cd ~/runtime-demo
findmnt --mountpoint /home/ubuntu/cp2-mount --types fuse.sshfs &&
  sudo env WORKDIR_MODE=client docker compose up --build --wait
```

Условие `findmnt` перед запуском защищает от подключения пустого каталога ВМ.
При `WORKDIR_MODE=client` локальный драйвер томов Docker подключает
`/home/ubuntu/cp2-mount` в контейнер как `/work` через bind.
[Bind mounts в Docker](https://docs.docker.com/engine/storage/bind-mounts/)

## 4. Проверить оба направления и release

**Вкладка 4, Mac, корень репозитория.** Команды ниже используют демонстрационный
токен базового Compose и mock-модель. Содержимое файла появляется уже после
открытия сессии. Агент должен вернуть ту же строку и записать её в другой файл.

```sh
python3 -m runtime.client --url http://127.0.0.1:18080 connect
uuidgen > ~/cp2-demo-work/from-mac.txt
python3 -m runtime.client --url http://127.0.0.1:18080 chat 'MOCK {"tool":"RunCommand","arguments":{"command":"cat from-mac.txt && cat from-mac.txt > from-agent.txt"}}'
python3 -m runtime.client --url http://127.0.0.1:18080 release
cmp ~/cp2-demo-work/from-mac.txt ~/cp2-demo-work/from-agent.txt && echo 'Оба файла сохранились'
```

**Завершение.** Во вкладке Ubuntu выполнить команды ниже, затем на Mac остановить
SSH-туннель и rclone сочетанием Ctrl+C в их вкладках. Запустить стенд ещё раз
можно с шага 2, используя созданные папки и ключи.

```sh
cd ~/runtime-demo
sudo env WORKDIR_MODE=client docker compose down -v
fusermount3 -u ~/cp2-mount
```

В режиме `client` операция `release` закрывает сессию, сбрасывает кеш операций
и сохраняет содержимое экспорта. Пока старый bind подключён, этот экземпляр
sandbox отклоняет новую сессию с HTTP 409. Для полной версии ЧП2 управление
экспортом и туннелем перейдёт в клиент, а подготовка mount, обработка обрыва
и отмонтирование — в серверный менеджер. Для проверки RO в ручном стенде
запустить отдельную сессию с `--read-only` у rclone и опцией `o: bind,ro` у
тома `client` в Compose, затем проверить чтение и отказ записи.
