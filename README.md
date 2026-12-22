# JavDB Scraper

A Windows-friendly tool that exports publicly visible JavDB listing metadata to an Excel workbook with cover images embedded in the cells.

## Run
```powershell
JavDB-Scraper.exe
JavDB-Scraper.exe "https://javdb.com/?page=2" --pages 3 --output results.xlsx
```

The Excel workbook contains embedded cover thumbnails, title, code (when present), detail-page URL, and cover-image URL. Images are downloaded and embedded in the workbook, so they remain visible when the file is opened offline.

## Build
GitHub Actions builds a Windows executable automatically on pushes to `main`. You can also start it manually from **Actions → Build Windows EXE → Run workflow**. Download the generated ZIP from the completed run's **Artifacts** section.

This tool does not bypass login, CAPTCHA, access controls, or anti-bot restrictions. Availability and page structure can change.
