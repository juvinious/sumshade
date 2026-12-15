#include "x11_overlay.hpp"

#ifdef QUICKCALC_HAVE_XCB
#include <QByteArray>
#include <QGuiApplication>

#if QT_CONFIG(xcb)
#include <xcb/xcb.h>

#include <cstdlib>
#include <memory>

namespace {

xcb_connection_t* connection()
{
    if (QGuiApplication::platformName() != QStringLiteral("xcb")) {
        return nullptr;
    }
    auto* x11 = qGuiApp->nativeInterface<QNativeInterface::QX11Application>();
    return x11 ? x11->connection() : nullptr;
}

// XCB allocates replies with malloc.
template<typename T>
using Reply = std::unique_ptr<T, decltype(&std::free)>;

}  // namespace
#endif

namespace presentation {

bool canCheckX11Overlay()
{
#if QT_CONFIG(xcb)
    return connection() != nullptr;
#else
    return false;
#endif
}

bool hasX11Compositing(WId window)
{
#if QT_CONFIG(xcb)
    auto* xcb = connection();
    if (!xcb || !window) {
        return false;
    }

    // _NET_WM_CM_Sn is per X server screen (root), not per RandR monitor.
    // Use the actual window's root rather than a Qt screen index or DISPLAY suffix.
    const auto geometryRequest = xcb_get_geometry(xcb, window);
    const Reply<xcb_get_geometry_reply_t> geometry{
        xcb_get_geometry_reply(xcb, geometryRequest, nullptr), std::free};
    if (!geometry || geometry->depth != 32) {
        return false;
    }
    int screenNumber = 0;
    auto root = xcb_setup_roots_iterator(xcb_get_setup(xcb));
    for (; root.rem && root.data->root != geometry->root; xcb_screen_next(&root)) {
        ++screenNumber;
    }
    if (!root.rem) {
        return false;
    }

    const auto selectionName = "_NET_WM_CM_S" + QByteArray::number(screenNumber);
    const auto atomRequest = xcb_intern_atom(xcb, true, selectionName.size(),
                                             selectionName.constData());
    const Reply<xcb_intern_atom_reply_t> atom{
        xcb_intern_atom_reply(xcb, atomRequest, nullptr), std::free};
    if (!atom || atom->atom == XCB_ATOM_NONE) {
        return false;
    }
    const auto ownerRequest = xcb_get_selection_owner(xcb, atom->atom);
    const Reply<xcb_get_selection_owner_reply_t> owner{
        xcb_get_selection_owner_reply(xcb, ownerRequest, nullptr), std::free};
    return owner && owner->owner != XCB_WINDOW_NONE;
#else
    Q_UNUSED(window);
    return false;
#endif
}

}  // namespace presentation
#endif
