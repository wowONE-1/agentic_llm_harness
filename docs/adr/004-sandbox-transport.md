# 004. HTTP/JSON по Unix socket

Статус: принято. Прежняя редакция с TCP в сети Compose имеет статус superseded.

`provision`, `exec`, `collect`, `cancel` и `release` используют HTTP/JSON.
В исходном варианте сокет был TCP. Теперь gateway и supervisor разделяют
том с локальным Unix-сокетом. Файловые права разрешают доступ только supervisor
и группе gateway. Это позволяет отключить IP-сеть контейнера.

`exec` отдаёт один итоговый `result` и кеширует его по `operation_id`.
stdout доступен после завершения. Стрим событий хода реализован в gateway.
Альтернативы — gRPC streaming с внешней библиотекой или запуск JSONL через Docker API,
который потребовал бы выдать gateway доступ к управлению контейнерами.
