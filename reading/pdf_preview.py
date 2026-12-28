"""Single-document PDF worker. The parent bounds elapsed time and discards errors."""
from base64 import b64encode
from io import BytesIO
import json
import math
import os
import re
import sys


def limits():
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        try:
            os.nice(8)
        except PermissionError:
            pass


def inspect(stream):
    import pypdfium2 as pdf
    doc=pdf.PdfDocument(stream)
    try:
        meta=doc.get_metadata_dict(skip_empty=True)
        result={'author':meta.get('Author','')[:120],'pages':len(doc)}
        lines=[]
        for n in range(min(4,len(doc))):
            page=doc[n]
            try:
                if n==0:
                    w,h=page.get_size()
                    if math.isfinite(w+h) and 0<min(w,h) and max(w,h)<20000:
                        bitmap=page.render(scale=min(2,400/w,600/h),may_draw_forms=False)
                        try:
                            image=bitmap.to_pil().convert('RGB')
                            low,high=image.convert('L').getextrema()
                            if high-low>15:
                                data=BytesIO()
                                image.save(data,format='JPEG',quality=84)
                                result['image']=b64encode(data.getvalue()).decode('ascii')
                        finally:
                            bitmap.close()
                text=page.get_textpage()
                try:
                    if 0<text.count_chars()<=30000:
                        lines.extend(text.get_text_bounded()[:5000].splitlines())
                finally:
                    text.close()
            finally:
                page.close()
        result['front']='\n'.join(re.sub(r'\s+',' ',s).strip() for s in lines if s.strip())[:12000]
        return result
    finally:
        doc.close()


if __name__=='__main__':
    limits()
    # Opening the original happens only in the owning reader, never by user URL.
    with os.fdopen(int(sys.argv[1]),'rb') as original:
        print(json.dumps(inspect(original),ensure_ascii=True))
