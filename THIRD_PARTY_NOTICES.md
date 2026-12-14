# Third-party notices

agent-desk is released under the MIT licence (see `LICENSE`). This file lists what the distribution bundles or derives from, with the notices those projects require.

## JetBrains Mono

The wheel ships the Regular and Bold weights of JetBrains Mono, the font the displays draw with.

- Project: https://github.com/JetBrains/JetBrainsMono
- Licence: SIL Open Font License, Version 1.1
- Files: `src/agent_desk/assets/fonts/JetBrainsMono-Regular.ttf` and `JetBrainsMono-Bold.ttf`
- Full licence text and copyright: `src/agent_desk/assets/fonts/OFL.txt`, shipped next to the fonts

## Turing display protocol

The wire encoding in `src/agent_desk/displays/turing/protocol.py` is adapted from usb-lcd-dashboard, which is MIT licensed.

- Project: https://github.com/viktorkav/usb-lcd-dashboard
- Read at commit: 6f2470c5779c1ffaeed01fb83ac6d067c5698835 (`shared.py`, "Screen driver")

The upstream notice, copied verbatim:

```
MIT License

Copyright (c) 2026 ViktorKav

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
