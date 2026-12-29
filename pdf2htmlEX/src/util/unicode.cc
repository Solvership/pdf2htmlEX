/*
 * Unicode manipulation functions
 *
 * Copyright (C) 2012-2014 Lu Wang <coolwanglu@gmail.com>
 */

#include <algorithm>
#include <iostream>
#include <string>

#include <GlobalParams.h>

#include "pdf2htmlEX-config.h"

#include "unicode.h"

namespace pdf2htmlEX {

using std::cerr;
using std::endl;
using std::ostream;

Unicode map_to_private(CharCode code)
{
    Unicode private_mapping = (Unicode)(code + 0xE600); // DCRH: Stupid mobile safari uses code points in 0xe000 - 0xe5ff range to switch to emoji font
    if(private_mapping > 0xF65F) // DCRH: More emoji-avoiding for mobile safari (see http://www.fileformat.info/info/unicode/block/private_use_area/utf8test.htm)
    {
        private_mapping = (Unicode)((private_mapping - 0xF65F) + 0xF0000);
        if(private_mapping > 0xFFFFD)
        {
            private_mapping = (Unicode)((private_mapping - 0xFFFFD) + 0x100000);
            if(private_mapping > 0x10FFFD)
            {
                cerr << "Warning: all private use unicode are used" << endl;
            }
        }
    }
    return private_mapping;
}

/*
 * A glyph gets a single code point, so a ligature whose text is several
 * letters ("f" "i" in the ToUnicode map, or a glyph named "f_i") would get a
 * private-use one, and its letters would be lost from the text. The Latin
 * ligatures have a code point of their own (U+FB00-FB06, and IJ / ij), which
 * normalizes (NFKC) to the letters. 0 if the letters are not one of them.
 */
static Unicode latin_ligature(Unicode const * u, int len)
{
    static const struct { Unicode ligature; int len; Unicode letters[3]; } ligatures[] = {
        {0xFB00, 2, {'f', 'f'}},
        {0xFB01, 2, {'f', 'i'}},
        {0xFB02, 2, {'f', 'l'}},
        {0xFB03, 3, {'f', 'f', 'i'}},
        {0xFB04, 3, {'f', 'f', 'l'}},
        {0xFB05, 2, {0x17F, 't'}},
        {0xFB06, 2, {'s', 't'}},
        {0x0132, 2, {'I', 'J'}},
        {0x0133, 2, {'i', 'j'}},
    };
    for(const auto & l : ligatures)
        if(l.len == len && std::equal(u, u + len, l.letters))
            return l.ligature;
    return 0;
}

// the glyph name of a ligature by its parts ("f_i", "f_f_l"), as the Adobe Glyph List names them
static Unicode ligature_from_name(const char * cname)
{
    std::string name = cname;
    if(name.find('_') == std::string::npos)
        return 0;
    Unicode letters[3];
    int len = 0;
    size_t start = 0;
    while(start <= name.size())
    {
        size_t end = name.find('_', start);
        if(end == std::string::npos)
            end = name.size();
        if(len == 3)
            return 0;
        letters[len++] = globalParams->mapNameToUnicodeText(name.substr(start, end - start).c_str());
        start = end + 1;
    }
    return latin_ligature(letters, len);
}

static bool is_latin_ligature(Unicode u)
{
    return (u >= 0xFB00 && u <= 0xFB06) || u == 0x0132 || u == 0x0133;
}

Unicode unicode_from_font (CharCode code, GfxFont * font)
{
    if(!font->isCIDFont())
    {
        auto * font2 = dynamic_cast<Gfx8BitFont*>(font);
        assert(font2 != nullptr);
        const char * cname = font2->getCharName(code);
        // may be untranslated ligature
        if(cname)
        {
            Unicode ou = globalParams->mapNameToUnicodeText(cname);
            if(!is_illegal_unicode(ou))
                return ou;
            ou = ligature_from_name(cname);
            if(ou)
                return ou;
        }
    }

    return map_to_private(code);
}

Unicode check_unicode(Unicode const * u, int len, CharCode code, GfxFont * font)
{
    if(len == 0)
    {
        // no ToUnicode entry: only a ligature is taken from the glyph name here
        Unicode ou = unicode_from_font(code, font);
        return is_latin_ligature(ou) ? ou : map_to_private(code);
    }

    if(len == 1)
    {
        if(!is_illegal_unicode(*u))
            return *u;
        // A no-break space is a space. It is not written as itself, because CSS word-spacing
        // applies to it, and not from its glyph name: a subset font names the code's slot in
        // the base encoding, so LibreOffice's no-break space became "D", "K" or "7".
        if(*u == 0xA0)
            return ' ';
    }

    Unicode ligature = latin_ligature(u, len);
    if(ligature)
        return ligature;

    return unicode_from_font(code, font);
}

} //namespace pdf2htmlEX
