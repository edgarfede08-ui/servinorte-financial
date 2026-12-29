"""Los estados son anotaciones del proceso, nunca ramas comerciales nuevas."""
from collections import defaultdict
from .validation import STATES,display_date


def apply_status_bubbles(result,anchor):
    nodes=result['nodes'];states=[n for n in nodes if n['kind']=='state'];groups=defaultdict(list)
    for state in states:
        kinds=('payment',) if state['title']==STATES[5] else ('rep',) if state['title']==STATES[6] else ('purchase_order',) if state['title']==STATES[2] else ('correction',) if 'Refacturación' in state['title'] else ()
        choices=[n for n in nodes if n['kind'] in kinds and not n.get('bubble')]
        parent=choices[0]['id'] if len(choices)==1 else anchor
        groups[parent].append(state)
    nodes[:]=[n for n in nodes if n not in states]
    for parent,records in groups.items():
        records.sort(key=lambda n:(n['date'],n['id']));last=records[-1];node=dict(last)
        node.update(id='status_annotation_'+parent,parent=parent,bubble=True,kind='state',title=last['title'],caption='Registro: '+display_date(last['date']),
            formats=[],amount='',status='Estado registrado',detail='Estados históricos conservados:\n\n'+'\n\n'.join(n['title']+' · '+display_date(n['date'])+'\n'+n['detail'] for n in records),source_ids=[sid for n in records for sid in n.get('source_ids',[])])
        nodes.append(node)
