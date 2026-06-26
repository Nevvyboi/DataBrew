# Branded email wrapper for the Email Composer.
# Wraps user-written body text in a professional DataBrew layout.

import re

from django.utils.html import escape

# ── Light-mode color tokens (inline -> no CSS vars in email) ──────────
L = {
    'bg0':   '#f5f4f0',
    'bg1':   '#ffffff',
    'bg2':   '#f8f7f4',
    'edge':  '#e2e1dc',
    'ink0':  '#1a1a1a',
    'ink1':  '#3a3a3a',
    'ink2':  '#6a6a6a',
    'ink3':  '#9a9a9a',
}

_SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif"
_SERIF = "Georgia,'Times New Roman',serif"

_CUP_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" '
    'stroke-linecap="round" width="20" height="20" '
    'style="vertical-align:middle;display:inline-block;">'
    '<path d="M18 8h1a4 4 0 0 1 0 8h-1"/>'
    '<path d="M2 8h16v9a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V8z"/>'
    '<line x1="6" y1="1" x2="6" y2="4"/>'
    '<line x1="10" y1="1" x2="10" y2="4"/>'
    '<line x1="14" y1="1" x2="14" y2="4"/>'
    '</svg>'
)


def _body_to_html(text, ac):
    """Convert plain text body to styled HTML paragraphs.

    Blank lines become paragraph breaks. Lines starting with - or * become
    bullet points. Lines starting with # become subheadings.
    """
    lines = text.strip().split('\n')
    html_parts = []
    in_list = False

    for line in lines:
        stripped = line.strip()

        # blank line
        if not stripped:
            if in_list:
                html_parts.append('</table>')
                in_list = False
            continue

        escaped = escape(stripped)

        # subheading (# prefix)
        if stripped.startswith('# '):
            if in_list:
                html_parts.append('</table>')
                in_list = False
            heading = escape(stripped[2:])
            html_parts.append(
                f'<h2 style="margin:20px 0 8px;font-family:{_SERIF};font-size:20px;'
                f'font-weight:600;color:{L["ink0"]};line-height:1.3;">{heading}</h2>'
            )

        # bullet point (- or * prefix)
        elif re.match(r'^[-*]\s', stripped):
            bullet_text = escape(stripped[2:])
            if not in_list:
                html_parts.append(
                    '<table cellpadding="0" cellspacing="0" style="margin:8px 0;">'
                )
                in_list = True
            html_parts.append(
                f'<tr><td style="width:20px;vertical-align:top;color:{ac};'
                f'font-weight:700;font-size:14px;padding:3px 0;">&#8226;</td>'
                f'<td style="font-size:14px;color:{L["ink1"]};line-height:1.7;'
                f'padding:3px 0;">{bullet_text}</td></tr>'
            )

        # regular paragraph
        else:
            if in_list:
                html_parts.append('</table>')
                in_list = False
            html_parts.append(
                f'<p style="margin:0 0 12px;font-size:14px;color:{L["ink1"]};'
                f'line-height:1.8;font-family:{_SANS};">{escaped}</p>'
            )

    if in_list:
        html_parts.append('</table>')

    return '\n'.join(html_parts)


def build_branded_email(body_text, accent_color='#e8740c'):
    """Wrap user body text in a branded DataBrew email layout."""
    ac = accent_color
    body_html = _body_to_html(body_text, ac)

    return f'''<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:{L['bg0']};font-family:{_SANS};">
<table width="100%" cellpadding="0" cellspacing="0" style="background:{L['bg0']};padding:40px 20px;">
<tr><td align="center">
<table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:{L['bg1']};border-radius:16px;border:1px solid {L['edge']};overflow:hidden;">

<!-- Logo bar -->
<tr><td style="padding:24px 32px 20px;background:{L['bg1']};border-bottom:1px solid {L['edge']};">
  <table cellpadding="0" cellspacing="0"><tr>
    <td style="width:38px;height:38px;background:{ac};border-radius:10px;text-align:center;vertical-align:middle;line-height:38px;font-size:0;">
      {_CUP_SVG}
    </td>
    <td style="padding-left:10px;font-size:18px;font-weight:700;color:{L['ink0']};font-family:{_SANS};">
      Data<span style="color:{ac};">Brew</span>
    </td>
  </tr></table>
</td></tr>

<!-- Body -->
<tr><td style="padding:28px 32px;background:{L['bg1']};">
  {body_html}
</td></tr>

<!-- Footer -->
<tr><td style="padding:28px 32px;background:{L['bg1']};border-top:1px solid {L['edge']};text-align:center;">
  <p style="margin:0 0 6px;font-size:12px;color:{L['ink3']};font-family:{_SANS};">
    Raw data in. Clear insights out. &middot; Johannesburg, South Africa
  </p>
  <p style="margin:0;font-size:12px;color:{L['ink3']};font-family:{_SANS};">
    <a href="https://databrew.co.za" style="color:{ac};text-decoration:none;">Website</a>
    &nbsp;&middot;&nbsp;
    <a href="https://linkedin.com/company/databrew-za" style="color:{ac};text-decoration:none;">LinkedIn</a>
  </p>
</td></tr>

</table>
</td></tr></table>
</body></html>'''
