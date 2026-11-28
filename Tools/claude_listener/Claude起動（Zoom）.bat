@echo off
rem Zoom mode: uses virtual audio cables (see ZOOM.md).
rem To add options, write them after EXTRA_ARGS= (e.g. set EXTRA_ARGS=--voice 8 --followup-sec 10)
set EXTRA_ARGS=
call "%~dp0scripts\run_windows.bat" --zoom %EXTRA_ARGS%
