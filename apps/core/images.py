#Uploaded pictures: only the kinds a browser shows, judged by the file itself and not by
#what the sender says it is.

IMAGE_TYPES = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp', 'GIF': 'image/gif'}
SERVED_TYPES = frozenset(IMAGE_TYPES.values())


def open_image(file, formats = ('JPEG', 'PNG', 'WEBP')):
    from PIL import Image
    return Image.open(file, formats = list(formats))


def image_type(data):
    #The content type of these bytes, or '' when they are not one of our kinds of picture.
    from io import BytesIO
    try:
        with open_image(BytesIO(data), tuple(IMAGE_TYPES)) as im:
            fmt = im.format
            im.verify()
        return IMAGE_TYPES.get(fmt, '')
    except Exception:
        return ''
