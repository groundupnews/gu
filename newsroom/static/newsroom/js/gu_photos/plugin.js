// The "Add photos" button, the menu on photos in the article and photos dropped on it.
// The window itself is in picker.js.
(function () {
    'use strict';

    var VERSION = '?v=20270102';

    function isWide() {
        var box = document.getElementById('id_undistracted_layout');
        var body = document.getElementById('article_body');
        return !!((box && box.checked) || (body && body.hasAttribute('data-wide-photos')));
    }

    // Old articles have a counter with only an id
    var PHOTOS = 'img:not(.gu_counter):not(#gu_counter)';

    function isPhoto(el) {
        return el && el.type === CKEDITOR.NODE_ELEMENT && el.is('img') &&
            !el.hasClass('gu_counter') && el.getId() !== 'gu_counter' && !el.data('cke-real-element-type') &&
            !el.data('cke-realelement');
    }

    function isCaption(el) {
        return el && el.type === CKEDITOR.NODE_ELEMENT && el.is('p') && el.hasClass('caption') &&
            !el.$.querySelector(PHOTOS); // some old captions have a photo inside
    }

    function isEmpty(el) {
        return el.is('p') && !el.findOne('img, iframe') &&
            !el.getText().replace(/[\s\u00a0\u200b]/g, '');
    }

    function nextElement(el) {
        return el.getNext(function (node) { return node.type === CKEDITOR.NODE_ELEMENT; });
    }

    // {block, caption, link} for a photo in the article
    function partsOf(img) {
        var figure = img.getAscendant('figure');
        var link = img.getAscendant('a');
        var block = figure || img.getAscendant({ p: 1, div: 1 }) || img;
        if (block.isReadOnly && block.hasClass('cke_editable')) {
            block = img;
        }
        var caption = figure ? figure.findOne('figcaption') : nextElement(block);
        return {
            figure: figure, link: link, block: block,
            caption: figure || isCaption(caption) ? caption : null
        };
    }

    // Where new photos go: {node, before} or null for the end
    function findPlace(editor) {
        var root = editor.editable();
        var selection = editor.getSelection();
        var range = selection && selection.getRanges()[0];
        if (!root || !range) {
            return null;
        }
        var node = range.startContainer;
        if (node.equals(root)) {
            node = root.getChild(range.startOffset);
            if (node && node.type === CKEDITOR.NODE_ELEMENT && !isEmpty(node)) {
                return { node: node, before: true };
            }
        }
        while (node && node.getParent() && !node.getParent().equals(root)) {
            node = node.getParent();
        }
        if (!node || !node.getParent()) {
            return null;
        }
        if (node.type !== CKEDITOR.NODE_ELEMENT) {
            return { node: node };
        }
        if (isEmpty(node) && !isCaption(node)) {
            return { node: node, replace: true };
        }
        var photo = node.$.querySelector(PHOTOS);
        if (!photo && !isCaption(node) && range.checkBoundaryOfElement(node, CKEDITOR.START)) {
            return { node: node, before: true };
        }
        var next = nextElement(node);
        return { node: photo && isCaption(next) ? next : node };
    }

    function attribute(text) {
        return CKEDITOR.tools.htmlEncodeAttr(text);
    }

    function insert(editor, place, photos) {
        var root = editor.editable();
        var html = photos.map(function (photo) {
            return '<p><img alt="' + attribute(photo.alt) + '" src="' + attribute(photo.src) + '" /></p>' +
                (photo.caption ? '<p class="caption">' + photo.caption + '</p>' : '');
        }).join('');
        editor.fire('saveSnapshot');
        var holder = new CKEDITOR.dom.element('div', editor.document);
        holder.setHtml(editor.dataProcessor.toHtml(html, { context: 'div', fixForBody: false }));
        var first = null, last = null, node;
        // the article may have changed while the window was open
        if (place && !root.contains(place.node)) {
            place = null;
        }
        while ((node = holder.getFirst())) {
            if (last) {
                node.insertAfter(last);
            } else if (!place) {
                root.append(node);
            } else if (place.before) {
                node.insertBefore(place.node);
            } else {
                node.insertAfter(place.node);
            }
            last = node;
            first = first || node;
        }
        if (place && place.replace) {
            place.node.remove();
        }
        editor.focus();
        var range = editor.createRange();
        var after = nextElement(last);
        if (after && after.is('p') && !isCaption(after)) {
            range.moveToElementEditStart(after);
        } else {
            range.moveToElementEditEnd(last);
        }
        range.select();
        editor.fire('saveSnapshot');
        first.scrollIntoView();
    }

    function update(editor, img, photo) {
        if (!editor.editable().contains(img)) {
            return;
        }
        var parts = partsOf(img);
        editor.fire('saveSnapshot');
        img.setAttribute('alt', photo.alt);
        if (photo.src) {
            img.setAttribute('src', photo.src);
            img.data('cke-saved-src', photo.src);
            ['width', 'height', 'srcset', 'style'].forEach(function (name) { img.removeAttribute(name); });
            img.removeClass('too_big');
            img.removeClass('warn_big');
            // links to the old photo. Saving the article makes a new link
            if (parts.link && parts.link.hasClass('bigger-image')) {
                parts.link.remove(true);
            }
        }
        if (photo.caption === null) {
            // not changed
        } else if (parts.caption && photo.caption) {
            parts.caption.setHtml(photo.caption);
        } else if (parts.caption) {
            parts.caption.remove();
        } else if (photo.caption) {
            var caption = new CKEDITOR.dom.element(parts.figure ? 'figcaption' : 'p', editor.document);
            caption.setHtml(photo.caption);
            if (parts.figure) {
                parts.figure.append(caption);
            } else {
                caption.addClass('caption');
                caption.insertAfter(parts.block);
            }
        }
        editor.fire('saveSnapshot');
    }

    function remove(editor, img) {
        var parts = partsOf(img);
        editor.fire('saveSnapshot');
        if (parts.figure && parts.figure.$.querySelectorAll(PHOTOS).length > 1) {
            parts.figure = parts.caption = null; // other photos in the figure still use them
            parts.block = img.getAscendant('p') || img;
        }
        if (parts.caption) {
            parts.caption.remove();
        }
        (parts.link || img).remove();
        if (parts.block.getParent() && (parts.figure || isEmpty(parts.block))) {
            parts.block.remove();
        }
        editor.fire('saveSnapshot');
    }

    function withPicker(plugin, callback) {
        if (window.GUPhotos && window.GUPhotoEditor) {
            callback(window.GUPhotos);
            return;
        }
        var files = ['editor.js', 'picker.js'].map(function (file) { return plugin.path + file + VERSION; });
        CKEDITOR.scriptLoader.load(files, function () {
            if (window.GUPhotos && window.GUPhotoEditor) {
                callback(window.GUPhotos);
            } else {
                window.alert('The photo window could not be loaded. Please check your connection and try again.');
            }
        });
    }

    function makeMenu(editor, edit) {
        var host, buttons, current = null;

        function build() {
            host = document.createElement('div');
            var shadow = host.attachShadow({ mode: 'open' });
            shadow.innerHTML =
                '<style>' +
                ':host{position:fixed;z-index:9990;display:none}' +
                'div{display:flex;padding:4px;border-radius:4px;background:#fff;box-shadow:0 0 0 1px #9AA5A9,0 4px 14px rgba(21,31,34,.25)}' +
                'button{min-height:34px;padding:0 12px;border:0;border-radius:3px;background:none;color:#151F22;cursor:pointer;' +
                'font:700 14px/1 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}' +
                'button:hover{background:#E6E9EA}button:focus-visible{outline:2px solid #00B1F0}' +
                '</style>' +
                '<div role="toolbar" aria-label="Photo"><button type="button">Edit photo and caption</button>' +
                '<button type="button">Remove</button></div>';
            buttons = shadow.querySelectorAll('button');
            // or the editor loses its cursor
            host.addEventListener('mousedown', function (e) { e.preventDefault(); });
            buttons[0].addEventListener('click', function () { var img = current; hide(); edit(img); });
            buttons[1].addEventListener('click', function () { var img = current; hide(); remove(editor, img); });
            document.body.appendChild(host);
        }

        function place() {
            if (!current) {
                return;
            }
            if (!editor.editable() || !editor.editable().contains(current)) {
                hide();
                return;
            }
            var box = current.$.getBoundingClientRect();
            var top = box.top, left = box.left, low = 0, high = window.innerHeight;
            var frame = current.getWindow().$.frameElement;
            if (frame) {
                var outer = frame.getBoundingClientRect();
                top += outer.top;
                left += outer.left;
                low = Math.max(low, outer.top);
                high = Math.min(high, outer.bottom);
            }
            var bottom = top + box.height;
            if (bottom < low + 50 || top > high - 50) {
                host.style.display = 'none';
                return;
            }
            host.style.display = 'block';
            host.style.left = Math.max(8, left + 10) + 'px';
            host.style.top = Math.max(low + 10, top + 10) + 'px';
        }

        function show(img) {
            if (!host) {
                build();
            }
            current = img;
            place();
        }

        function hide() {
            current = null;
            if (host) {
                host.style.display = 'none';
            }
        }

        window.addEventListener('scroll', place, true);
        window.addEventListener('resize', place);
        editor.on('destroy', function () {
            window.removeEventListener('scroll', place, true);
            window.removeEventListener('resize', place);
            if (host) {
                host.remove();
            }
        });
        return { show: show, hide: hide, place: place };
    }

    CKEDITOR.plugins.add('guphotos', {
        onLoad: function () {
            var style = document.createElement('style');
            style.textContent =
                '.cke_button__guphotos_label{display:inline!important;font-weight:600}' +
                '.cke_button__guphotos_icon{background-size:16px!important}';
            document.head.appendChild(style);
        },

        init: function (editor) {
            var plugin = this;

            function add(files) {
                var place = findPlace(editor);
                withPicker(plugin, function (picker) {
                    picker.add({
                        wide: isWide(), files: files,
                        onDone: function (photos) { insert(editor, place, photos); }
                    });
                });
            }

            function edit(img) {
                var parts = partsOf(img);
                withPicker(plugin, function (picker) {
                    picker.edit({
                        wide: isWide(),
                        src: img.data('cke-saved-src') || img.getAttribute('src'),
                        alt: img.getAttribute('alt') || '',
                        caption: parts.caption ? parts.caption.getHtml() : '',
                        onDone: function (photos) { update(editor, img, photos[0]); }
                    });
                });
            }

            var menu = makeMenu(editor, edit);

            editor.addCommand('guphotos', {
                editorFocus: false, canUndo: false,
                exec: function () {
                    menu.hide();
                    add();
                }
            });
            editor.ui.addButton('GUPhotos', {
                label: 'Add photos',
                command: 'guphotos',
                icon: plugin.path + 'icon.svg',
                toolbar: 'insert,1'
            });

            editor.on('contentDom', function () {
                var editable = editor.editable();
                editable.attachListener(editable, 'click', function (evt) {
                    var target = evt.data.getTarget();
                    if (isPhoto(target) && !editor.readOnly) {
                        evt.data.preventDefault();
                        menu.show(target);
                    } else {
                        menu.hide();
                    }
                });
                if (!editable.isInline()) {
                    editable.attachListener(editor.window, 'scroll', menu.place);
                }
            });
            editor.on('key', menu.hide);
            editor.on('blur', menu.hide);
            editor.on('mode', menu.hide);

            editor.on('afterCommandExec', function (evt) {
                if (evt.data.name !== 'enter') {
                    return;
                }
                var path = editor.elementPath();
                var block = path && path.block;
                if (isCaption(block) && isEmpty(block) && isCaption(block.getPrevious())) {
                    block.removeClass('caption');
                }
            });

            // after the image and link plugins, which would open their dialogs
            editor.on('doubleclick', function (evt) {
                if (isPhoto(evt.data.element) && !editor.readOnly) {
                    evt.data.dialog = null;
                    menu.hide();
                    edit(evt.data.element);
                }
            }, null, null, 900);

            // uploadimage handles pasted photos
            editor.on('paste', function (evt) {
                var transfer = evt.data.dataTransfer;
                var count = evt.data.method === 'drop' && transfer ? transfer.getFilesCount() : 0;
                if (!count || transfer.getTransferType(editor) !== CKEDITOR.DATA_TRANSFER_EXTERNAL ||
                    transfer.getData('text/html')) {
                    return;
                }
                var files = [];
                for (var i = 0; i < count; i++) {
                    files.push(transfer.getFile(i));
                }
                files = files.filter(Boolean);
                if (files.some(function (file) { return /^image\//.test(file.type) || /\.hei[cf]$/i.test(file.name); })) {
                    evt.cancel();
                    add(files);
                }
            }, null, null, 1);
        }
    });
})();
