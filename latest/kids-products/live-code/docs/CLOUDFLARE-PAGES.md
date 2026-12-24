# Выкладка статического сайта на Cloudflare Pages

## 1. Первичная авторизация Wrangler
```powershell
npx wrangler login
```

## 2. Сборка статической папки `out-site`
```powershell
npm run build:site -- --export-dir ./exported-release --origin https://pages.dev --out ./out-site
```

## 3. Прямая загрузка (Direct Upload) в продакшн
```powershell
npm run deploy:pages
```

## 4. Предпросмотр (Preview) для отдельной ветки
```powershell
npx wrangler pages deploy ./out-site --project-name mega-catalog-v2 --branch preview
```
