@echo off
rem Builds the phone app and puts it where the desktop app serves it from.
if not exist "%JAVA_HOME%\bin\java.exe" set "JAVA_HOME=C:\Program Files\Android\Android Studio\jbr"
pushd "%~dp0phone"
call "%~dp0phone\gradlew.bat" assembleRelease || (popd & exit /b 1)
popd
copy /y "%~dp0phone\app\build\outputs\apk\release\app-release.apk" "%~dp0understood\Understood.apk" >nul
echo Built understood\Understood.apk
