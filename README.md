# JavDB Scraper

A small Windows-friendly command-line tool that exports publicly visible JavDB listing metadata to CSV.

## Run
```powershell
JavDB-Scraper.exe
JavDB-Scraper.exe "https://javdb.com/?page=2" --pages 3 --output results.csv
```

The CSV contains title, code (when present), detail-page URL, and cover-image URL.

## Build
GitHub Actions builds a Windows executable automatically on pushes to `main`. You can also start it manually from **Actions → Build Windows EXE → Run workflow**. Download the generated ZIP from the completed run's **Artifacts** section.

This tool does not bypass login, CAPTCHA, access controls, or anti-bot restrictions. Availability and page structure can change.
