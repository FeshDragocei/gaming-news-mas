# Cloudflare Worker: надёжный запуск каждые 45 минут

Зачем: GitHub `schedule` на бесплатных публичных раннерах фактически запускается
3–6 раз в сутки вместо 32. Worker по своему крону дёргает `workflow_dispatch` —
это запускает workflow сразу и стабильно.

Расписание — только окно публикации 9:00–21:00 МСК (06:00–18:00 UTC), 17 запусков:

```
0,45 6-18/3 * * *
30 7-18/3 * * *
15 8-18/3 * * *
```

## 1. Создать PAT в GitHub

1. GitHub → Settings → Developer settings → **Personal access tokens** → Fine-grained tokens.
2. Repository access: **Only select repositories** → `gaming-news-mas`.
3. Permissions → Repository permissions → **Actions: Read and write**.
4. Срок: 90 дней или год. Сгенерировать и скопировать токен (показывается один раз).

## 2. Создать Worker

1. Cloudflare Dashboard → **Workers & Pages** → **Create** → **Worker**.
2. Имя: `gaming-news-cron`, Deploy.
3. **Edit code** → вставить содержимое `worker.js` → Deploy.
4. Settings → **Variables and Secrets**:
   - `GITHUB_REPO` = `FeshDragocei/gaming-news-mas`
   - `WORKFLOW_FILE` = `publish-v2.yml`
   - `GITHUB_TOKEN` = PAT, тип **Secret**
5. Settings → **Triggers** → **Cron Triggers** → добавить три строки:
   ```
   0,45 6-18/3 * * *
   30 7-18/3 * * *
   15 8-18/3 * * *
   ```

   - `GITHUB_TOKEN` = PAT, тип **Secret**
   - `TEST_KEY` = любая длинная случайная строка, тип **Secret** (для ручной проверки)
5. Settings → **Triggers** → **Cron Triggers** → добавить три строки:
   ```
   0,45 6-18/3 * * *
   30 7-18/3 * * *
   15 8-18/3 * * *
   ```

## 3. Проверить

1. Settings → **Domains & Routes**: включён адрес вида
   `https://gaming-news-cron.<твой-поддомен>.workers.dev`.
2. Открой в браузере:
   `https://gaming-news-cron.<твой-поддомен>.workers.dev/?key=<TEST_KEY>`
3. Должно ответить `dispatched`.
4. GitHub → Actions → publish-v2: появится прогон `workflow_dispatch` от `FeshDragocei`.
   В логе шага **Run one cycle** — `mode: live`, затем публикация.

Если ответ `failed 401` — PAT без права Actions или истёк.
Если `failed 404` — неверные `GITHUB_REPO`/`WORKFLOW_FILE`.
Если `404 Not found` в браузере — неверный `key` или `TEST_KEY` не задан.

## Взаимодействие с GitHub schedule

Расписание в `publish-v2.yml` можно оставить как резерв: запуски редкие, а `concurrency`
и проверка URL не дают выйти дублям. Если хочешь убрать полностью — удали блок `schedule`
из workflow.

## Безопасность

- PAT хранится только в Worker как Secret и не попадает в репозиторий.
- Права PAT минимальные: один репозиторий, только Actions.
- Токен можно отозвать в любой момент: GitHub → Settings → Developer settings → токен → Revoke.
