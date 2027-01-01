//Two helpers for building HTML out of text (names, labels, messages).
//esc(x)   : for text between tags and inside quoted attributes.
//jsArg(x) : for a quoted argument inside an onclick="..." attribute.
(function () {
  var MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;' };
  window.esc = window.escHtml = function (x) {
    return x == null ? '' : String(x).replace(/[&<>"'`]/g, function (c) { return MAP[c]; });
  };
  //Everything but letters, digits, space and a few marks becomes \uXXXX, so neither the
  //HTML reader nor the script reader can see a quote or a tag.
  window.jsArg = function (x) {
    return x == null ? '' : String(x).replace(/[^A-Za-z0-9 _.,:-]/g, function (c) {
      return '\\u' + ('000' + c.charCodeAt(0).toString(16)).slice(-4);
    });
  };
})();
