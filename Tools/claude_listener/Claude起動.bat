@echo off
rem Home mode: listen with the PC microphone.
rem To add options, write them after EXTRA_ARGS= (e.g. set EXTRA_ARGS=--voice 8 --speed 1.2)
set EXTRA_ARGS=
call "%~dp0scripts\run_windows.bat" %EXTRA_ARGS%
