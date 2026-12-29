"""Árbol de revisiones y bitácora interactiva del pedido; nodos seleccionables."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPen, QBrush, QPainter,QPainterPath
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsEllipseItem, QGraphicsRectItem
from .validation import display_date, display_dates_text, cash

class TimelineView(QGraphicsView):
    def __init__(self,graph,parent=None):
        super().__init__(parent);self.graph=graph;self.scene_data=QGraphicsScene(self);self.setScene(self.scene_data)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor('#f7fafc'));self.setMinimumHeight(350)
        self.nodes={};self.draw_graph()
    def text(self,x,y,text,color='#213c50',width=None):
        item=self.scene_data.addText(str(text));item.setDefaultTextColor(QColor(color));item.setPos(x,y)
        if width:item.setTextWidth(width)
        return item
    def draw_graph(self):
        scene=self.scene_data;graph=self.graph
        self.text(15,5,'COTIZACIONES Y REVISIONES',width=650)
        quote_by_id={q['id']:q for q in graph['quotes']};lanes={};positions={};next_lane=0
        for index,q in enumerate(graph['quotes']):
            if not q['parent_id'] or q['parent_id'] not in positions:
                lane=next_lane;next_lane+=1
            else:
                # Cada nueva revisión ocupa una rama visible; conserva el enlace a su padre.
                lane=next_lane;next_lane+=1
            lanes[q['id']]=lane
            x=45+lane*48;y=58+index*85;positions[q['id']]=(x,y)
            parent=positions.get(q['parent_id'])
            if parent:
                scene.addLine(parent[0],parent[1],parent[0],y,QPen(QColor('#668aac'),2))
                scene.addLine(parent[0],y,x,y,QPen(QColor('#668aac'),2))
            color='#167b8c' if q['accepted'] else '#7b64b8'
            node=scene.addEllipse(x-6,y-6,12,12,QPen(QColor(color),2),QBrush(QColor('white')))
            node.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable)
            node.setToolTip(f"{q['folio']}\n{display_date(q['date'])}\n{cash(q['total'],q['currency'])}\n"+('Cotización vigente' if q['accepted'] else 'Revisión / alternativa'))
            self.nodes['quote:'+str(q['id'])]=node
            self.text(85+len(graph['quotes'])*48,y-19,f"{q['folio']}  ·  {display_date(q['date'])}  ·  {cash(q['total'],q['currency'])}\n"+('Vigente' if q['accepted'] else 'Revisión / alternativa'),width=700)
        top=80+len(graph['quotes'])*85
        fulfillment=graph.get('fulfillment')
        if fulfillment and (fulfillment['deliveries'] or fulfillment['invoices']):
            self.text(15,top,'ENTREGAS Y FACTURAS · AVANCES INDEPENDIENTES',width=1000);base=top+65;delivery_positions={}
            if not fulfillment['deliveries']:self.text(30,base,'Cantidades / fechas\nde entrega por registrar.','#60798c',260)
            for index,batch in enumerate(fulfillment['deliveries']):
                x=48;y=base+index*180;delivery_positions[batch['id']]=(x,y);color='#167b8c' if batch['active'] else '#9b5960'
                node=scene.addEllipse(x-6,y-6,12,12,QPen(QColor(color),2),QBrush(QColor('white')));node.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable)
                node.setToolTip(batch['concepts']+'\n'+batch['notes']);self.nodes['delivery:'+str(batch['id'])]=node
                self.text(78,y-24,f'Entrega #{batch["id"]} · {display_date(batch["date"])}\n{batch["state"]}\n'+batch['concepts'][:160],color,265)
            for index,inv in enumerate(fulfillment['invoices']):
                x=395;y=base+index*180;color='#81919b' if not inv['active'] else '#17643b' if not inv['balance'] else '#865100'
                for ident in inv['delivery_ids']:
                    if ident in delivery_positions:
                        start=delivery_positions[ident];path=QPainterPath(QPointF(start[0]+7,start[1]));path.cubicTo(QPointF(300,start[1]),QPointF(330,y),QPointF(x-7,y));scene.addPath(path,QPen(QColor('#8caab8'),1.5))
                node=scene.addEllipse(x-6,y-6,12,12,QPen(QColor(color),2),QBrush(QColor('white')));node.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable)
                node.setToolTip(inv['uuid']+'\n'+inv['concepts']);self.nodes['invoice:'+str(inv['id'])]=node
                detail=f'{inv["uuid"]}\n{inv["payment_status"]} · Neto {cash(inv["total"],inv["currency"])} · Saldo {cash(inv["balance"],inv["currency"])}\nPago(s) estimado(s): '+display_dates_text(inv['due_dates'] or 'Por programar')+'\nPortal: '+display_date(inv['portal_date'] or 'Por confirmar')+' · '+inv['rep_status']
                if inv['rep_uuids']:detail+='\nREP: '+inv['rep_uuids']
                self.text(420,y-24,detail,color,780)
            top=base+max(len(fulfillment['deliveries']),len(fulfillment['invoices']),1)*180+20
        corrections=graph.get('corrections',[])
        if corrections:
            self.text(15,top,'CORRECCIONES DE FACTURAS Y COMPLEMENTOS',width=850)
            for index,correction in enumerate(corrections):
                y=top+60+index*140
                for side,x in [('original',46),('replacement',112)]:
                    node=scene.addEllipse(x-6,y-6,12,12,QPen(QColor('#7b64b8'),2),QBrush(QColor('white')))
                    node.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable)
                    node.setToolTip(correction[side+'_uuid']+'\n'+correction['reason']+'\n'+correction['status'])
                    self.nodes['correction:'+str(correction['id'])+':'+side]=node
                scene.addLine(46,y,46,y+34,QPen(QColor('#7b64b8'),2))
                scene.addLine(46,y+34,112,y+34,QPen(QColor('#7b64b8'),2))
                scene.addLine(112,y+34,112,y,QPen(QColor('#7b64b8'),2))
                title=('Complemento' if correction['kind']=='P' else 'Factura')+' · '+correction['status']+' · '+display_date(correction['created'])
                self.text(146,y-22,title,'#7b64b8',850)
                self.text(146,y+4,'Original: '+correction['original_uuid']+'\nCorregido: '+correction['replacement_uuid']+'\n'+correction['reason'][:130],width=850)
            top+=70+len(corrections)*140
        self.text(15,top,'LÍNEA DEL TIEMPO DEL PEDIDO',width=700)
        from .tracking_map import grouped_events
        events=grouped_events(graph['events'])
        if not events:self.text(30,top+45,'Sin eventos registrados.',width=600)
        for index,e in enumerate(events):
            y=top+62+index*105;x=46
            if index:scene.addLine(x,y-105,x,y,QPen(QColor('#668aac'),3))
            color='#b44c50' if 'cancel' in e['action'].lower() or 'anulad' in e['action'].lower() else '#167b8c'
            node=scene.addEllipse(x-6,y-6,12,12,QPen(QColor(color),2),QBrush(QColor('white')))
            node.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable)
            node.setToolTip(display_date(e['created'])+'\n'+e['action']+'\n'+display_dates_text(e['notes']))
            for source_id in e['source_ids']:self.nodes['event:'+str(source_id)]=node
            self.text(78,y-24,display_date(e['created'])+'  |  '+e['action'],color,width=850)
            detail=self.text(78,y+1,display_dates_text(e['notes'])[:180]+('…' if len(e['notes'])>180 else ''),'#60798c',850)
            detail.setToolTip(display_dates_text(e['notes']))
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-15,-15,20,25))
    def wheelEvent(self,event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor=1.15 if event.angleDelta().y()>0 else 1/1.15
            if .35<self.transform().m11()*factor<2.5:self.scale(factor,factor)
            event.accept()
        else:super().wheelEvent(event)
