"""Render the four vector strokes from the app wordmark at Windows icon sizes."""
from PIL import Image, ImageDraw
from pathlib import Path

canvas = Image.new("RGBA", (512,512))
pen = ImageDraw.Draw(canvas)
pen.rounded_rectangle((0,0,511,511),108,fill="#122340")
for color, points in [
    ("#65efdb", [(3,28),(9,28),(14,28),(15,10),(21,10),(36,10)]),
    ("#65efdb", [(3,20),(8,20),(13,20),(13,4),(20,4),(29,4)]),
    ("#73adff", [(6,35),(11,35),(19,35),(19,18),(25,18),(37,18)]),
    ("#73adff", [(21,34),(21,34),(24,30),(24,26),(28,26),(35,26)])]:
    def at(t):
        r = 1-t
        return tuple(36+11*sum(x*y for x,y in zip(axis,(r**3,3*t*r*r,3*t*t*r,t**3)))
                     for axis in zip(*points[1:5]))
    path = [(36+11*points[0][0],36+11*points[0][1])]+[at(i/100) for i in range(101)]
    path += [(36+11*points[-1][0],36+11*points[-1][1])]
    pen.line(path,fill=color,width=39,joint="curve")
    for x,y in [path[0],path[-1]]:
        pen.ellipse((x-19,y-19,x+19,y+19),fill=color)
canvas.save(Path(__file__).parent/"ui"/"flowlab.ico",sizes=[(x,x) for x in (16,24,32,48,64,128,256)])

