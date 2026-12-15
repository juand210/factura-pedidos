@echo off
:: Genera un SECRET_KEY aleatorio y lo deja en el portapapeles, listo para pegar en Vercel.
powershell -NoProfile -Command "$b = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); Set-Clipboard ([Convert]::ToBase64String($b).Replace('+','-').Replace('/','_'))" && echo SECRET_KEY copiada al portapapeles: peguela en Vercel con Ctrl+V.
pause
