// SPDX-License-Identifier: GPL-3.0-or-later
// Smallest native application for the NAC: one window, drawn by app.qml with the Qt 5.5 of the unit.
#include <QGuiApplication>
#include <QQuickView>
#include <QUrl>

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    QQuickView view;
    view.setTitle(QStringLiteral("nac-emu-example"));
    view.setResizeMode(QQuickView::SizeRootObjectToView);
    view.setSource(QUrl::fromLocalFile(argc > 1 ? QString::fromLocal8Bit(argv[1]) : QStringLiteral("app.qml")));
    view.setFlags(Qt::FramelessWindowHint);      // no title bar: the NAC has none
    view.resize(1920, 720);
    view.show();
    return app.exec();
}
