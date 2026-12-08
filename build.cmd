@echo off
rem Build the desktop app: tests, UI build, Tauri installer. Options: see scripts\build_desktop.ps1
rem   build              full build (installer in desktop\src-tauri\target\release\bundle\nsis)
rem   build -CheckOnly   tests + UI build + cargo check
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_desktop.ps1" %*
