"""
Visualiser et élaguer un arbre de décision scikit-learn de façon interactive.

Deux vues, enregistrées chacune dans une page HTML (bibliothèque D3.js) :
- create_tree : l'arbre classique, couleur des nœuds selon leur impureté ;
- create_sankey : un diagramme de Sankey, chaque nœud est une barre empilée
  (une couleur par classe, hauteur proportionnelle au nombre d'échantillons).

Dans les deux vues, un clic sur un nœud le replie ou le déplie, et le survol
d'une feuille affiche sa prédiction, son impureté et les règles qui y mènent.
afficher() montre la page HTML directement dans le notebook (Jupyter ou Colab).

Code d'origine : Daily Dose of Data Science (Avi Chawla, 2023), traduit et
corrigé par MonShotData (compatible scikit-learn 1.4 et plus récent).
"""
import copy
import html
import json
import os
import sys

import jinja2
import matplotlib
import matplotlib.pyplot as plt
import numpy as np

# Les gabarits HTML sont rangés à côté de ce fichier
DOSSIER_GABARITS = os.path.dirname(os.path.abspath(__file__))


def _get_tree_info(X, tree_model, target_names, target_colors, color_map):
    '''
    récupère les informations utiles de l'arbre

    :param X: DataFrame pandas
        jeu de données sur lequel le modèle a été entraîné
    :param tree_model: un DecisionTreeClassifier de sklearn déjà entraîné
    :param target_names: liste
        liste des noms des classes cibles
    :param target_colors: liste, None par défaut
        liste des couleurs des classes cibles
    :param color_map: chaîne, None par défaut
        nom d'une palette matplotlib, comme 'tab10'
    :return:
        dictionnaire des informations utiles
    '''
    # classe les variables en 3 types : binaires, entières et flottantes
    binary_features = []
    for col in X.columns.values:
        if list(sorted(np.unique(X[col].values))) == [0, 1]:
            binary_features.append(col)

    int_features = []
    for col in list(set(X.columns.values) - set(binary_features)):
        if list(X[col].map(int).values) == list(X[col].values):
            int_features.append(col)

    # récupère les noms des variables
    feature_names = X.columns.values

    # vérifie les noms des classes cibles
    n_classes = int(tree_model.tree_.n_classes[0])
    if type(target_names) != list or len(target_names) != n_classes:
        raise ValueError("target_names doit être une liste de longueur %d." % n_classes)

    # couleur associée à chaque classe cible
    if target_colors is None:
        cm = plt.get_cmap(color_map if color_map is not None else 'tab20')
        target_colors = []
        for n in range(n_classes):
            target_colors.append(str(matplotlib.colors.rgb2hex(cm(n + 1))))

    tree_info = {
        'tree_model': tree_model,
        # les feuilles ont l'indice -2 : on ne lit leur variable jamais
        'features': [feature_names[i] for i in tree_model.tree_.feature],
        'binary_features': binary_features,
        'int_features': int_features,
        'target_names': target_names,
        'target_colors': target_colors
    }
    return tree_info


def _parse_tree(node_id, parent, pos, tree_info):
    '''
    analyse la structure de l'arbre

    :param node_id: entier
        identifiant du nœud
    :param parent: entier
        identifiant du nœud parent
    :param pos: chaîne
        position du nœud
    :param tree_info: dict
        informations sur le modèle d'arbre
    :return:
        structure complète de l'arbre
    '''
    tree_model = tree_info['tree_model']
    features = tree_info['features']
    binary_features = tree_info['binary_features']
    int_features = tree_info['int_features']
    target_names = tree_info['target_names']

    node = {}
    if parent == 'null':
        node['name'] = "RACINE"
    else:
        feature = features[parent]
        seuil = tree_model.tree_.threshold[parent]
        if pos == 'left':
            if feature in binary_features:
                node['name'] = feature + ': 0'
            elif feature in int_features:
                node['name'] = feature + " <= " + str(int(seuil))
            else:
                node['name'] = feature + " <= " + str(round(seuil, 3))
        else:
            if feature in binary_features:
                node['name'] = feature + ': 1'
            elif feature in int_features:
                node['name'] = feature + " > " + str(int(seuil))
            else:
                node['name'] = feature + " > " + str(round(seuil, 3))
    try:
        node['parent'] = int(parent)
    except ValueError:
        node['parent'] = parent

    node['self'] = int(node_id)
    node['sample'] = int(tree_model.tree_.n_node_samples[node_id])
    node['impurity'] = round(float(tree_model.tree_.impurity[node_id]), 3)
    # Depuis scikit-learn 1.4, tree_.value stocke des proportions (et non plus des effectifs).
    # On les repasse en effectifs, sinon tous les nœuds valent [0, 0, 0] et prédisent la 1re classe.
    # (même résultat avec les anciennes versions, qui stockaient déjà des effectifs)
    proportions = tree_model.tree_.value[node_id][0]
    effectifs = proportions / proportions.sum() * tree_model.tree_.weighted_n_node_samples[node_id]
    node['value'] = [int(round(c)) for c in effectifs]
    node['predict'] = target_names[int(np.argmax(node['value']))]
    node['color'] = tree_info['target_colors'][int(np.argmax(node['value']))]
    node['pos'] = pos

    if tree_model.tree_.children_left[node_id] != -1 or tree_model.tree_.children_right[node_id] != -1:
        node['children'] = []
        if tree_model.tree_.children_left[node_id] != -1:
            child = tree_model.tree_.children_left[node_id]
            node['children'].append(_parse_tree(child, node_id, 'left', tree_info))
        if tree_model.tree_.children_right[node_id] != -1:
            child = tree_model.tree_.children_right[node_id]
            node['children'].append(_parse_tree(child, node_id, 'right', tree_info))
    return node


def _extract_rules(node_id, parent, pos, tree_rules, tree_info):
    '''
    extrait les règles de chaque nœud de l'arbre

    :param node_id: entier
        identifiant du nœud
    :param parent: entier
        identifiant du nœud parent
    :param pos: chaîne
        position du nœud
    :param tree_rules: dict
        clé : node_id, valeur : règle
    :param tree_info: dict
        informations sur le modèle d'arbre
    :return:
        tree_rules complet
    '''
    features = tree_info['features']
    tree_model = tree_info['tree_model']

    tree_rules[node_id] = {}
    tree_rules[node_id]['features'] = {}

    if parent != "null":
        previous = copy.deepcopy(tree_rules[parent]['features'])
        tree_rules[node_id]['features'] = previous
        feat = features[parent]
        thre = tree_model.tree_.threshold[parent]
        if feat not in previous.keys():
            tree_rules[node_id]['features'][feat] = [-sys.maxsize, sys.maxsize]
        if pos == "left":
            origin = tree_rules[node_id]['features'][feat][1]
            tree_rules[node_id]['features'][feat][1] = np.min([thre, origin])
        if pos == "right":
            origin = tree_rules[node_id]['features'][feat][0]
            tree_rules[node_id]['features'][feat][0] = np.max([thre, origin])

    if tree_model.tree_.children_left[node_id] != -1:
        child = tree_model.tree_.children_left[node_id]
        _extract_rules(child, node_id, "left", tree_rules, tree_info)

    if tree_model.tree_.children_right[node_id] != -1:
        child = tree_model.tree_.children_right[node_id]
        _extract_rules(child, node_id, "right", tree_rules, tree_info)

    return tree_rules


def _clean_rules(tree_rules, tree_info):
    '''
    nettoie les règles de chaque branche

    :param tree_rules: dict
        clé : node_id, valeur : règle
    :param tree_info: dict
        informations sur le modèle d'arbre
    :return:
        règles nettoyées, avec la même structure que tree_rules
    '''
    tree_rules_clean = {}
    for key in tree_rules.keys():
        key = int(key)
        node = copy.deepcopy(tree_rules[key])
        rules = []
        if node['features'].keys():
            for k in node['features'].keys():
                feat = node['features'][k]
                if k in tree_info['binary_features']:
                    if feat[0] == -sys.maxsize:
                        rule = k + ': 0'
                    else:
                        rule = k + ': 1'
                elif k in tree_info['int_features']:
                    if feat[0] == -sys.maxsize:
                        rule = k + ' <= ' + str(int(feat[1]))
                    elif feat[1] == sys.maxsize:
                        rule = k + ' > ' + str(int(feat[0]))
                    else:
                        rule = str(int(feat[0])) + ' < ' + k + ' <= ' + str(int(feat[1]))
                else:
                    if feat[0] == -sys.maxsize:
                        rule = k + ' <= ' + str(round(feat[1], 3))
                    elif feat[1] == sys.maxsize:
                        rule = k + ' > ' + str(round(feat[0], 3))
                    else:
                        rule = str(round(feat[0], 3)) + ' < ' + k + ' <= ' + str(round(feat[1], 3))
                rules.append(rule)
            rules = sorted(rules, key=lambda x: len(x))
        tree_rules_clean[key] = rules
    return tree_rules_clean


def _preparer(tree_model, X, target_names, target_colors, color_map):
    '''
    prépare la structure de l'arbre et ses règles, communes aux deux vues
    '''
    tree_info = _get_tree_info(X, tree_model, list(target_names), target_colors, color_map)
    final_tree = _parse_tree(0, "null", "null", tree_info)
    tree_rules = _extract_rules(0, "null", "null", {}, tree_info)
    tree_rules_clean = _clean_rules(tree_rules, tree_info)
    return tree_info, final_tree, tree_rules_clean


def _ecrire_page(nom_gabarit, valeurs, save_path):
    '''
    remplit un gabarit HTML et enregistre la page
    '''
    with open(os.path.join(DOSSIER_GABARITS, nom_gabarit), encoding='utf-8') as f:
        template = jinja2.Template(f.read())
    with open(save_path, 'w', encoding='utf-8') as fh:
        fh.write(template.render(valeurs))
    print(f'Enregistré dans {save_path}')


def create_tree(tree_model, X, target_names, save_path,
                target_colors=None, color_map='tab10', width=1200, height=1000):
    '''
    visualise un DecisionTreeClassifier de sklearn sous forme d'arbre classique

    :param tree_model: un DecisionTreeClassifier de sklearn déjà entraîné
    :param X: DataFrame pandas
        jeu de données sur lequel le modèle a été entraîné
    :param target_names: liste
        liste des noms des classes cibles
    :param save_path: chaîne
        chemin de la page HTML à enregistrer
    :param target_colors: liste, None par défaut
        liste des couleurs des classes cibles
    :param color_map: chaîne, 'tab10' par défaut
        nom d'une palette matplotlib
    :param width: entier
        largeur de la page html
    :param height: entier
        hauteur de la page html
    '''
    tree_info, final_tree, tree_rules_clean = _preparer(
        tree_model, X, target_names, target_colors, color_map)
    _ecrire_page('tree_template.html', {
        'tree': json.dumps(final_tree), 'rule': json.dumps(tree_rules_clean),
        'num_node': tree_model.tree_.capacity,
        'tree_depth': tree_model.tree_.max_depth,
        'width': width, 'height': height, 'n_classes': tree_model.n_classes_
    }, save_path)


def create_sankey(tree_model, X, target_names, save_path,
                  target_colors=None, color_map='tab10', width=1200, height=1000):
    '''
    visualise un DecisionTreeClassifier de sklearn sous forme de diagramme de Sankey

    :param tree_model: un DecisionTreeClassifier de sklearn déjà entraîné
    :param X: DataFrame pandas
        jeu de données sur lequel le modèle a été entraîné
    :param target_names: liste
        liste des noms des classes cibles
    :param save_path: chaîne
        chemin de la page HTML à enregistrer
    :param target_colors: liste, None par défaut
        liste des couleurs des classes cibles
    :param color_map: chaîne, 'tab10' par défaut
        nom d'une palette matplotlib
    :param width: entier
        largeur de la page html
    :param height: entier
        hauteur de la page html
    '''
    tree_info, final_tree, tree_rules_clean = _preparer(
        tree_model, X, target_names, target_colors, color_map)
    _ecrire_page('sankey_template.html', {
        'tree': json.dumps(final_tree), 'rule': json.dumps(tree_rules_clean),
        'num_node': tree_model.tree_.capacity,
        'tree_depth': tree_model.tree_.max_depth,
        'width': width, 'height': height, 'target_colors': tree_info['target_colors'],
        'max_samples': int(np.max(tree_model.tree_.n_node_samples)),
        'min_samples': int(np.min(tree_model.tree_.n_node_samples)),
    }, save_path)


def afficher(save_path, width=1000, height=650):
    '''
    affiche une page HTML enregistrée directement dans le notebook

    La page est placée dans un cadre (iframe) : elle reste interactive dans
    Jupyter comme dans Colab, et deux diagrammes ne se mélangent pas.
    Sur GitHub, les notebooks ne lancent pas de JavaScript : ouvre le notebook
    dans Colab ou Jupyter pour voir le diagramme.
    '''
    import warnings
    from IPython.display import HTML
    with open(save_path, encoding='utf-8') as f:
        page = f.read()
    with warnings.catch_warnings():
        # IPython conseille IFrame, mais IFrame pointe vers un fichier que Colab ne sert pas
        warnings.simplefilter('ignore', UserWarning)
        return HTML(f'<iframe srcdoc="{html.escape(page, quote=True)}" '
                    f'width="{width}" height="{height}" style="border:none"></iframe>')
