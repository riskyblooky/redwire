"""The word "DRAFT" as glyph outlines, for the draft watermark of both PDF
engines (``pdf/watermark.py`` draws it on a ReportLab canvas,
``paged/watermark.py`` writes it as SVG). Liberation Sans Bold, the
bundled sans (SIL OFL 1.1). Plain data: no rendering library."""

# Glyph outlines in font units (units per em 2048): M x y / L x y /
# C x1 y1 x2 y2 x y / Z. The word's advance width is 6939 units and its
# cap height 1409.
_UNITS_WIDE = 6939
_CAP_HEIGHT = 1409
_OUTLINE = (
    "M 1393 715 C 1393 570 1364 443 1308 334 C 1250 226 1170 143 1066 86 C 961 29 842 0 707 0 L 137 0 "
    "L 137 1409 L 647 1409 C 884 1409 1068 1349 1198 1230 C 1328 1110 1393 938 1393 715 Z M 1096 715 "
    "C 1096 866 1057 982 978 1062 C 899 1141 787 1181 641 1181 L 432 1181 L 432 228 L 682 228 C 809 "
    "228 909 272 984 359 C 1059 446 1096 565 1096 715 Z M 2584 0 L 2257 535 L 1911 535 L 1911 0 L "
    "1616 0 L 1616 1409 L 2320 1409 C 2488 1409 2618 1373 2709 1300 C 2800 1228 2846 1124 2846 989 C "
    "2846 890 2818 805 2762 734 C 2706 662 2630 615 2535 592 L 2916 0 Z M 2549 977 C 2549 1112 2462 "
    "1180 2289 1180 L 1911 1180 L 1911 764 L 2297 764 C 2380 764 2442 783 2485 820 C 2528 857 2549 "
    "910 2549 977 Z M 4091 0 L 3966 360 L 3429 360 L 3304 0 L 3009 0 L 3523 1409 L 3871 1409 L 4383 0 "
    "Z M 3697 1192 L 3691 1170 C 3684 1146 3676 1119 3667 1088 C 3658 1057 3600 889 3495 582 L 3900 "
    "582 L 3761 987 L 3718 1123 Z M 4869 1181 L 4869 745 L 5590 745 L 5590 517 L 4869 517 L 4869 0 L "
    "4574 0 L 4574 1409 L 5613 1409 L 5613 1181 Z M 6461 1181 L 6461 0 L 6166 0 L 6166 1181 L 5711 "
    "1181 L 5711 1409 L 6917 1409 L 6917 1181 Z "
)


def svg_path_data() -> str:
    """The outline as SVG path data (the same M / L / C / Z commands)."""
    return ' '.join(_OUTLINE.split())
