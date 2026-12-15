#pragma once

#include <QtGui/qwindowdefs.h>

namespace presentation {

#ifdef QUICKCALC_HAVE_XCB
bool canCheckX11Overlay();
bool hasX11Compositing(WId window);
#else
inline bool canCheckX11Overlay() { return false; }
inline bool hasX11Compositing(WId) { return false; }
#endif

}  // namespace presentation
