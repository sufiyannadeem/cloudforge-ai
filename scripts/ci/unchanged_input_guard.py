"""Fail before acquisition if any approved artifact is already in a retained manifest."""
def unchanged_inputs(objects, manifests):
    known={}
    for manifest in manifests:
        for item in manifest.get('objects',[]):
            pin=item.get('observed_sha256') or item.get('sha256')
            if pin:known.setdefault(pin,[]).append(item)
    return [{'name':obj.get('name'),'version':obj.get('version'),'sha256':obj['sha256'],'cached':known[obj['sha256']]} for obj in objects if obj.get('sha256') in known]
