
CKEDITOR.plugins.addExternal('guphotos', '/static/newsroom/js/gu_photos/',
                             'plugin.js?v=20270102');

CKEDITOR.editorConfig = function( config ) {
    config.toolbarGroups = [
	{ name: 'editing', groups: [ 'find', 'selection', 'editing' ] },
	{ name: 'clipboard', groups: [ 'clipboard', 'undo' ] },
		{ name: 'forms', groups: [ 'forms' ] },
		{ name: 'basicstyles', groups: [ 'basicstyles', 'cleanup' ] },
	{ name: 'paragraph', groups: [ 'list', 'indent', 'blocks',
                                       'align', 'bidi', 'paragraph' ] },
	{ name: 'links', groups: [ 'links' ] },
	{ name: 'insert', groups: [ 'insert' ] },
	'/',
	{ name: 'styles', groups: [ 'styles' ] },
	{ name: 'colors', groups: [ 'colors' ] },
	{ name: 'tools', groups: [ 'tools' ] },
	{ name: 'others', groups: [ 'others' ] },
	{ name: 'about', groups: [ 'about' ] },
	{ name: 'document', groups: [ 'document', 'doctools', 'mode' ] }
    ];

    config.removeButtons = 'Image,ExportPdf,NewPage,Preview,Print,Templates,Save,Cut,Copy,Paste,PasteText,PasteFromWord,Form,Checkbox,Radio,TextField,Textarea,Select,Button,ImageButton,HiddenField,CopyFormatting,JustifyLeft,JustifyCenter,JustifyRight,JustifyBlock,BidiLtr,BidiRtl,Language,PageBreak,About,Scayt';

    config.extraPlugins = 'find,sourcedialog,indentblock,youtube,uploadimage,guphotos';
    config.removePlugins =
        'contextmenu,liststyle,tabletools,tableselection,exportpdf';
    config.stylesSet = 'gu_styles';
    // config.scayt_sLang = 'en_GB';
    config.scayt_autoStartup = false;
    config.disableNativeSpellChecker = false;
    config.filebrowserBrowseUrl = '/admin/filebrowser/browse/?pop=3';
    config.filebrowserImageBrowseUrl = '/admin/filebrowser/browse/?pop=3&dir=images';
    config.filebrowserAudioBrowseUrl = '/admin/filebrowser/browse/?pop=3&dir=sound/summaries';
    config.extraAllowedContent = '*(*)';
    config.allowedContent = true;
    config.contentsCss = '/static/newsroom/css/ckeditor_styles.css';
    config.youtube_responsive = true;
    // Pasted images (e.g. from Word or Google Docs) are uploaded and
    // stored as files instead of being embedded in the article.
    config.uploadUrl = '/article_image_upload/';
    config.fileTools_requestHeaders = {
        'X-CSRFToken': (document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) || [])[1]
    };
    config.versionCheck = false;
};
