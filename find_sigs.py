import glob, ast

for folder in ['core', 'intelligence']:
    for f in glob.glob(f'{folder}/*.py'):
        try:
            tree = ast.parse(open(f, encoding='utf-8').read())
            for class_node in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
                for method in [m for m in class_node.body if isinstance(m, ast.FunctionDef) and m.name == '__init__']:
                    args = [a.arg for a in method.args.args if a.arg != 'self']
                    print(f"{class_node.name}: {args}")
        except Exception as e:
            pass
