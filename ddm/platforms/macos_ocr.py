"""Vision text recognition worker; stdout is the calendar OCR JSON protocol.

Run in a separate process so recognition can be cancelled without blocking Qt.
Image coordinates use the existing top-left, original-pixel convention.
"""
import json
from pathlib import Path
import sys


def recognize(path):
    import Foundation
    import Quartz
    import Vision

    url = Foundation.NSURL.fileURLWithPath_(str(Path(path).resolve()))
    source = Quartz.CGImageSourceCreateWithURL(url, None)
    if source is None:
        raise ValueError('Cannot open image')
    image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
    if image is None:
        raise ValueError('Cannot decode image')
    width, height = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)
    supported, error = request.supportedRecognitionLanguagesAndReturnError_(None)
    if error is not None:
        raise RuntimeError(str(error))
    languages = [name for name in ('zh-Hans', 'zh-Hant', 'en-US') if name in supported]
    if not languages:
        return {'error': 'language'}
    request.setRecognitionLanguages_(languages)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
    ok, error = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError(str(error))
    lines = []
    for observation in request.results() or ():
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        candidate = candidates[0]
        text = str(candidate.string())
        words, offset = [], 0
        for character in text:
            length = len(character.encode('utf-16-le')) // 2
            box, error = candidate.boundingBoxForRange_error_(
                Foundation.NSMakeRange(offset, length), None)
            offset += length
            if character.isspace():
                continue
            bounds = box.boundingBox() if box is not None else observation.boundingBox()
            words.append(dict(text=character, x=bounds.origin.x * width,
                              y=(1 - bounds.origin.y - bounds.size.height) * height,
                              width=bounds.size.width * width, height=bounds.size.height * height))
        if words:
            lines.append({'words': words})
    return {'passes': [{'lines': lines}]}


def main():
    try:
        result = recognize(sys.argv[1])
    except ImportError:
        result = {'error': 'dependency'}
    except (OSError, RuntimeError, ValueError, IndexError) as error:
        print(str(error), file=sys.stderr)
        result = {'error': 'recognition'}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
