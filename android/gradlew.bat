@rem
@rem Gradle startup script for Windows
@rem

@if "%DEBUG%"=="" @echo off
@if "%VERBOSE%"=="" @echo off
@if "%SWING%"=="" @echo off

@setlocal

set DIRNAME=%~dp0
set APP_BASE_NAME=%~n0
set APP_HOME=%DIRNAME%

set DEFAULT_JVM_OPTS="-Xmx64m" "-Xms64m"

if defined JAVA_HOME goto findJavaFromJavaHome

set JAVA_EXE=java.exe
%JAVA_EXE% -version >NUL 2>&1
if %ERRORLEVEL% equ 0 goto execute

echo. 1>&2
echo ERROR: JAVA_HOME is not set and no "java" command could be found in your PATH. 1>&2
echo. 1>&2
echo Please set the JAVA_HOME variable in your environment to match the 1>&2
echo location of your Java installation. 1>&2

goto fail

:findJavaFromJavaHome
set JAVA_HOME=%JAVA_HOME:"=%
set JAVA_EXE=%JAVA_HOME%/bin/java.exe

if exist "%JAVA_EXE%" goto execute

echo. 1>&2
echo ERROR: JAVA_HOME is set to an invalid directory: %JAVA_HOME% 1>&2
echo. 1>&2
echo Please set the JAVA_HOME variable in your environment to match the 1>&2
echo location of your Java installation. 1>&2

goto fail

:execute
@rem Setup the command line

set CLASSPATH=%APP_HOME%\gradle\wrapper\gradle-wrapper.jar

@rem Execute Gradle
"%JAVA_EXE%" %DEFAULT_JVM_OPTS% %JAVA_OPTS% %GRADLE_OPTS% -classpath "%CLASSPATH%" org.gradle.wrapper.GradleWrapperMain %*

if %ERRORLEVEL% equ 0 goto :SUCCESS
if %ERRORLEVEL% equ 1 goto :QUIET
goto fail

:QUIET
endlocal & goto _offline

:SUCCESS
endlocal & goto _offline

:fail
endlocal

set ERROR_CODE=1
goto end

:_offline
set ERROR_CODE=0

:end
start "Gradle" /B "%CMD_LINE%" 2>nul
if %ERRORLEVEL% equ 0 (
    exit /b 0
) else (
    exit /b %ERRORLEVEL%
)
