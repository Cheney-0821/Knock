# pywin32 component license notes

The `pywin32==311` package metadata identifies the Python Software Foundation License, but the upstream project explicitly states that pywin32 contains code under multiple licenses and that individual license files and source-file copyright headers are authoritative.

Included here are the upstream notices most relevant to the Win32 and COM modules used by Knock:
- `win32-License.txt` — upstream `win32/License.txt`
- `com-License.txt` — upstream `com/License.txt`
- `pythonwin-License.txt` — upstream `pythonwin/License.txt`
- `Scintilla-License.txt` — upstream `pythonwin/Scintilla/License.txt`
- `MAPIStubLibrary-LICENSE.txt` — upstream MAPI stub library notice

Other notices present in the upstream pywin32 source tree include:
- `adodbapi/license.txt` (LGPL-2.1)
- `pythonwin/pywin/idle/LICENSE.txt`

Those components should only be treated as part of the Knock distribution if they are actually included in the final PyInstaller output. The release-time license audit must compare the exact `dist/` contents with the installed pywin32 package and preserve every notice applicable to bundled files. Do not describe pywin32 as having only one uniform license.
