@echo off
rem One-command deploy: tests, UI build, API restart, health check. Options: see scripts\deploy.ps1
rem   deploy                       deploy what is on disk
rem   deploy -Message "what"       commit everything first, then deploy (and tag)
rem   deploy -CheckOnly            CI only (tests + build), no restart
rem   deploy -Rollback             restore the previous UI build
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\deploy.ps1" %*
