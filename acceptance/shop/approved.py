"""Platform-owned allowlist. Keys are exact Service, operation, and method."""
systems=['catalog','inventory','orders','payments','fulfillment','delivery']
reads={x:('items' if x in ['catalog','inventory'] else 'status') for x in systems}
writes={'orders':['create'],'inventory':['reserve','release'],'payments':['authorize','capture','void','refund'],'delivery':['dispatch']}
def role(service,method):
 if method=='GET':return 'AllReads'
 return 'Reservations' if service=='inventory' else 'ChainWriters'
def ops(system):
 return [(reads[system],'GET')]+[(op,'POST') for op in writes.get(system,[])]
