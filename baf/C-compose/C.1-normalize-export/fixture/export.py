def export(rows):
    return 'name,age\n' + ''.join(f'{name},{age}\n' for name, age in rows)
