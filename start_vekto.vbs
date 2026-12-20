Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Coding\vekto"
WshShell.Run """C:\Coding\vekto\.venv\Scripts\pythonw.exe"" -m core.server", 0, False
WScript.Sleep 2000
WshShell.CurrentDirectory = "C:\Coding\vekto\desktop_app"
WshShell.Run "cmd /c npm start", 0, False