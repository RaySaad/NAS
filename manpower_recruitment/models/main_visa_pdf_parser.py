"""Extract authorization header and profession allocations, never issued workers."""
import re
from .mofa_table_parser import clean


def parse_main_visa_pdf(reader):
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
        raise ValueError('unsupported PDF')
    text = '\n'.join(clean(page.extract_text()) for page in reader.pages)
    def header(label, pattern):
        match = re.search(label + r'\s*(' + pattern + ')', text)
        if not match:
            raise ValueError('missing header')
        return match[1]
    result = {
        'visa_number': header('(?:رقم الصادر|Visa Issued Number)', r'\d{10}'),
        'issue_date_hijri': header('(?:تاريخ التأشيرة|Visa Date)', r'1[34]\d{2}/\d{1,2}/\d{1,2}'),
        'establishment_number': header('(?:رقم الإقامة|Residence/National ID Number)', r'7\d{9}'),
    }
    rows = []
    in_section = False
    for page in reader.pages:
        spans = []
        width = float(page.mediabox.width)
        def visit(value, cm, tm, font, size):
            value = clean(value).translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789'))
            if value:
                x = (tm[4]*cm[0] + tm[5]*cm[2] + cm[4]) / width
                y = tm[4]*cm[1] + tm[5]*cm[3] + cm[5]
                spans.append((value, x, y))
        page.extract_text(visitor_text=visit)
        if any(t == 'Jobs List' for t,x,y in spans):
            # English Chrome layout: use stream order for first fragments whose
            # coordinates pypdf can misreport. Authorized count is the leftmost
            # count, not Available Number or the number of issued workers.
            top = next(y for t,x,y in spans if t == 'Jobs List')
            bottom = next((y for t,x,y in spans if t == 'Delegations in Embassies'), 30)
            anchors = [i for i,(t,x,y) in enumerate(spans)
                       if .06 < x < .10 and bottom < y < top - 70 and re.fullmatch(r'\d+',t)]
            for i in anchors:
                stop = next((j for j in range(i+1,len(spans)) if spans[j][0] == 'Add Delegation'), None)
                if stop is None:
                    raise ValueError('incomplete English allocation')
                cells = [t for t,x,y in spans[i+1:stop]]
                if len(cells) < 4 or not re.fullmatch(r'\d+', cells[-1]):
                    raise ValueError('unsupported English allocation')
                quantity = int(spans[i][0])
                if not 0 <= int(cells[-1]) <= quantity or quantity <= 0:
                    raise ValueError('invalid allocation quantity')
                rows.append(dict(worker_count=quantity, job_title=clean(' '.join(cells[:-3])),
                                 nationality_text=cells[-3], origin=cells[-2]))
            if not anchors:
                raise ValueError('no English allocation rows')
            break
        starts = [y for t,x,y in spans if t == 'قائمة المهن']
        if starts:
            in_section = True
        if not in_section:
            continue
        top = max(starts) if starts else float(page.mediabox.height)
        ends = [y for t,x,y in spans if y < top and t in (
            'التفاويض في الممثلية', 'طلبات التفاويض المطلوبة', 'التأشيرات الصادرة')]
        bottom = max(ends) if ends else 30
        band = [(t,x,y) for t,x,y in spans if bottom < y < top]
        # Recognize this authorization table independently of the worker table.
        headers = {t:(x,y) for t,x,y in band if t in ('المهنة','الجنسية','الأشخاص')}
        if not all(t in headers for t in ('المهنة','الجنسية','الأشخاص')):
            raise ValueError('unrecognized allocation table')
        if not (.70 < headers['المهنة'][0] < .85 and .50 < headers['الجنسية'][0] < .65):
            raise ValueError('unsupported allocation layout')
        header_y = min(y for x,y in headers.values())
        anchors = sorted([(t,x,y) for t,x,y in band if y < header_y-4 and x > .85 and re.fullmatch(r'\d+',t)], key=lambda v:-v[2])
        for i,(quantity,x,y) in enumerate(anchors):
            upper = (anchors[i-1][2]+y)/2 if i else header_y-4
            lower = (anchors[i+1][2]+y)/2 if i+1<len(anchors) else max(bottom,y-25)
            def cell(lo,hi):
                parts=sorted([(t,sx,sy) for t,sx,sy in band if lo<=sx<hi and lower<sy<upper], key=lambda v:(-round(v[2],1),v[1]))
                return clean(' '.join(t for t,_,_ in parts))
            row={'worker_count':int(quantity),'job_title':cell(.65,.85),
                 'nationality_text':cell(.53,.65),'origin':cell(.46,.53)}
            if row['worker_count']<=0 or not all(row[k] for k in ('job_title','nationality_text','origin')):
                raise ValueError('incomplete allocation')
            rows.append(row)
        if ends:
            break
    if not rows:
        raise ValueError('no allocations')
    result['lines']=rows
    return result
