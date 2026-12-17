# Remote Sensing Lab — frontend

Веб-интерфейс платформы: Next.js 15, TypeScript, Tailwind CSS v4, MapLibre GL v6, React Flow, ECharts, Zustand.

```bash
npm ci
npm run dev        # режим разработки, http://localhost:3000
npm run build      # продакшн-сборка
npm run start      # запуск собранной версии
npm run lint
```

Адрес backend API задаётся переменной `NEXT_PUBLIC_API_URL` (по умолчанию `http://localhost:8000`)
или в интерфейсе: «Sozlamalar» → «Backend API manzili».

Общий обзор и запуск всего проекта — в [README.md](../README.md), назначение каждой папки и файла —
в [STRUCTURE.md](../STRUCTURE.md#frontend--веб-интерфейс).
