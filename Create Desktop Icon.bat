@echo off
rem Adds the Data Workbench icon to the Desktop and Start menu (for example after restoring a backup
rem or moving this folder). The icon opens Data Workbench from THIS folder.
cd /d "%~dp0"
call "%~dp0Start Data Workbench.bat" --shortcut
