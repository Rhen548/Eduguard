"""Read-only display of audit history; retain the original message in full."""
import re


_URL = re.compile(r'https?://[^\s<>"\x27]+')


def activity_rows(entries):
    rows=[]
    for entry in entries:
        name=entry.user.get_full_name().strip() or entry.user.username
        words=name.split()
        initials=(words[0][0]+words[-1][0] if len(words)>1 else name[:2]).upper()
        message=entry.get_change_message() or 'Record updated.'
        urls=list(dict.fromkeys(match.group().rstrip('.,;') for match in _URL.finditer(message)))
        preview=_URL.sub('',message)
        preview=' '.join(preview.split()).strip(' ;') or message
        first,separator,remaining=preview.partition('. ')
        rows.append({
            'entry':entry,'account':name,'initials':initials,
            'summary':first+'.' if separator else first,'detail':remaining,
            'sources':[re.sub(r'^https?://','',url) for url in urls],
            'message':message,
        })
    return rows
