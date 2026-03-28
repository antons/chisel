#!/usr/bin/python

# Copyright (c) Facebook, Inc. and its affiliates. All Rights Reserved
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

import errno
import os
import time

import fbchisellldbbase as fb
import fbchisellldbobjecthelpers as objectHelpers
import lldb


def lldbcommands():
    return [FBVisualizeCommand()]


def _evaluateBooleanExpression(expression):
    result = fb.evaluateExpressionValue("(BOOL)({})".format(expression), printErrors=False)
    error = result.GetError()
    return fb.isSuccess(error) and result.GetValueAsUnsigned() != 0


def _evaluateTargetExpression(target):
    evaluatedTarget = fb.evaluateInputExpression(target, printErrors=False)
    if evaluatedTarget is not None:
        return evaluatedTarget

    objectTarget = target.replace("[self ", "[(id)self ")
    for expression in ["(id)({})".format(objectTarget), "(id)({})".format(target)]:
        result = fb.evaluateExpressionValue(expression, printErrors=False)
        if fb.isSuccess(result.GetError()) and result.GetValue() is not None:
            return result.GetValue()

    fb.evaluateExpressionValue("(id)({})".format(objectTarget), printErrors=True)
    return None


def _isMacintoshTarget():
    return lldb.debugger.GetSelectedTarget().GetTriple().find("apple-macosx") >= 0


def _isCGImage(target):
    return _evaluateBooleanExpression(
        "(unsigned long)CFGetTypeID((CFTypeRef){}) == (unsigned long)CGImageGetTypeID()".format(
            target
        )
    )


def _imageCommandForCGImage(target):
    if _isMacintoshTarget():
        return "(id)[(NSImage *)[NSImage alloc] initWithCGImage:{target} size:(NSSize){{(CGFloat)CGImageGetWidth({target}), (CGFloat)CGImageGetHeight({target})}}]".format(
            target=target
        )
    else:
        return "(id)[UIImage imageWithCGImage:{}]".format(target)


def _imageDataAddress(commandForImage):
    commandForImage = "(id)({})".format(commandForImage)

    if objectHelpers.isKindOfClass(commandForImage, "UIImage"):
        toPNG = "(id)UIImagePNGRepresentation({})".format(commandForImage)
    elif objectHelpers.isKindOfClass(commandForImage, "NSImage"):
        toPNG = "(id)[(NSBitmapImageRep *)[NSBitmapImageRep imageRepWithData:(NSData *)[(NSImage *){} TIFFRepresentation]] representationUsingType:4 properties:@{{}}]".format(
            commandForImage
        )
    else:
        print(
            "{} isn't supported. You can visualize UIImage or NSImage here.".format(
                objectHelpers.className(commandForImage)
            )
        )
        return None

    return fb.evaluateExpressionValue(toPNG, tryAllThreads=True).GetValue()


def _macintoshWindowImageForView(viewObject):
    result = fb.evaluateExpressionValue(
        "(id)({ NSView *chiselVisualizeView = (NSView *)"
        + viewObject
        + "; NSWindow *chiselVisualizeWindow = [chiselVisualizeView window]; id chiselVisualizeImage = nil; if (chiselVisualizeWindow != nil) { NSRect chiselVisualizeWindowRect = [chiselVisualizeView convertRect:[chiselVisualizeView bounds] toView:nil]; CGRect chiselVisualizeCGRect = CGRectMake(chiselVisualizeWindowRect.origin.x, chiselVisualizeWindowRect.origin.y, chiselVisualizeWindowRect.size.width, chiselVisualizeWindowRect.size.height); CGImageRef chiselVisualizeCGImage = ((CGImageRef (*)(id, SEL, CGRect, unsigned int))objc_msgSend)(chiselVisualizeWindow, @selector(_cgImageInRect:options:), chiselVisualizeCGRect, (unsigned int)0); if (chiselVisualizeCGImage != NULL) { chiselVisualizeImage = (id)[[NSImage alloc] initWithCGImage:chiselVisualizeCGImage size:NSZeroSize]; CGImageRelease(chiselVisualizeCGImage); } } chiselVisualizeImage; })",
        printErrors=False,
    )
    if fb.isSuccess(result.GetError()) and result.GetValue() is not None:
        return result.GetValue()
    return None


def _macintoshWindowImageForLayer(layerObject):
    result = fb.evaluateExpressionValue(
        "(id)({ CALayer *chiselVisualizeLayer = (CALayer *)"
        + layerObject
        + "; CALayer *chiselVisualizeRootLayer = chiselVisualizeLayer; NSView *chiselVisualizeHostView = nil; id chiselVisualizeImage = nil; while (chiselVisualizeRootLayer != nil) { id chiselVisualizeDelegate = [chiselVisualizeRootLayer delegate]; if ([chiselVisualizeDelegate isKindOfClass:[NSView class]]) { chiselVisualizeHostView = (NSView *)chiselVisualizeDelegate; break; } chiselVisualizeRootLayer = [chiselVisualizeRootLayer superlayer]; } if (chiselVisualizeHostView != nil && [chiselVisualizeHostView window] != nil && chiselVisualizeRootLayer != nil) { CGRect chiselVisualizeLayerRect = ((CGRect (*)(id, SEL, CGRect, id))objc_msgSend)(chiselVisualizeLayer, @selector(convertRect:toLayer:), [chiselVisualizeLayer bounds], chiselVisualizeRootLayer); NSRect chiselVisualizeViewRect = NSMakeRect(chiselVisualizeLayerRect.origin.x, chiselVisualizeLayerRect.origin.y, chiselVisualizeLayerRect.size.width, chiselVisualizeLayerRect.size.height); NSRect chiselVisualizeWindowRect = [chiselVisualizeHostView convertRect:chiselVisualizeViewRect toView:nil]; CGRect chiselVisualizeCGRect = CGRectMake(chiselVisualizeWindowRect.origin.x, chiselVisualizeWindowRect.origin.y, chiselVisualizeWindowRect.size.width, chiselVisualizeWindowRect.size.height); CGImageRef chiselVisualizeCGImage = ((CGImageRef (*)(id, SEL, CGRect, unsigned int))objc_msgSend)([chiselVisualizeHostView window], @selector(_cgImageInRect:options:), chiselVisualizeCGRect, (unsigned int)0); if (chiselVisualizeCGImage != NULL) { chiselVisualizeImage = (id)[[NSImage alloc] initWithCGImage:chiselVisualizeCGImage size:NSZeroSize]; CGImageRelease(chiselVisualizeCGImage); } } chiselVisualizeImage; })",
        printErrors=False,
    )
    if fb.isSuccess(result.GetError()) and result.GetValue() is not None:
        return result.GetValue()
    return None


def _expressionWasInterrupted(result):
    return (
        result.GetError() is not None
        and str(result.GetError()).find("Expression execution was interrupted") >= 0
    )


def _printMacintoshVisualizationInterruption(kind):
    print(
        "macOS {} visualization re-renders the target subtree when a direct window snapshot is unavailable. This target was interrupted while executing app drawing code.".format(
            kind
        )
    )


def _showImage(commandForImage):
    imageDirectory = "/tmp/xcode_debug_images/"

    imageName = time.strftime("%Y-%m-%d-%H-%M-%S", time.gmtime()) + ".png"
    imagePath = imageDirectory + imageName

    try:
        os.makedirs(imageDirectory)
    except OSError as e:
        if e.errno == errno.EEXIST and os.path.isdir(imageDirectory):
            pass
        else:
            raise

    imageDataAddress = _imageDataAddress(commandForImage)
    if imageDataAddress is None:
        return
    imageBytesStartAddress = fb.evaluateExpression(
        "(void *)[(id)" + imageDataAddress + " bytes]"
    )
    imageBytesLength = fb.evaluateExpression(
        "(NSUInteger)[(id)" + imageDataAddress + " length]"
    )

    address = int(imageBytesStartAddress, 16)
    length = int(imageBytesLength)

    if not (address or length):
        print("Could not get image data.")
        return

    process = lldb.debugger.GetSelectedTarget().GetProcess()
    error = lldb.SBError()
    mem = process.ReadMemory(address, length, error)

    if error is not None and str(error) != "success":
        print(error)
    else:
        with open(imagePath, "wb") as imgFile:
            imgFile.write(mem)
        os.system("open " + imagePath)


def _colorIsCGColorRef(color):
    color = "(CGColorRef)(" + color + ")"

    result = fb.evaluateExpressionValue(
        "(unsigned long)CFGetTypeID({color}) == (unsigned long)CGColorGetTypeID()".format(
            color=color
        )
    )

    if result.GetError() is not None and str(result.GetError()) != "success":
        print("got error: {}".format(result))
        return False
    else:
        isCFColor = result.GetValueAsUnsigned() != 0
        return isCFColor


def _showColor(color):
    color = "(" + color + ")"

    colorToUse = color
    isCF = _colorIsCGColorRef(color)
    if isCF:
        colorToUse = "[[UIColor alloc] initWithCGColor:(CGColorRef){}]".format(color)
    else:
        isCI = objectHelpers.isKindOfClass(color, "CIColor")
        if isCI:
            colorToUse = "[UIColor colorWithCIColor:(CIColor *){}]".format(color)

    imageSize = 58
    fb.evaluateEffect(
        "UIGraphicsBeginImageContextWithOptions((CGSize)CGSizeMake({imageSize}, {imageSize}), NO, 0.0)".format(
            imageSize=imageSize
        )
    )
    fb.evaluateEffect("[(id){} setFill]".format(colorToUse))
    fb.evaluateEffect(
        "UIRectFill((CGRect)CGRectMake(0.0, 0.0, {imageSize}, {imageSize}))".format(
            imageSize=imageSize
        )
    )

    result = fb.evaluateExpressionValue(
        "(UIImage *)UIGraphicsGetImageFromCurrentImageContext()"
    )
    if result.GetError() is not None and str(result.GetError()) != "success":
        print("got error {}".format(result))
        print(result.GetError())
    else:
        image = result.GetValue()
        _showImage(image)

    fb.evaluateEffect("UIGraphicsEndImageContext()")


def _showLayer(layer):
    layer = _evaluateTargetExpression(layer)
    if layer is None:
        return

    layerObject = "((id)(void *){})".format(layer)
    width = float(
        fb.evaluateExpression(
            '(CGFloat)[(NSNumber *)['
            + layerObject
            + ' valueForKeyPath:@"bounds.size.width"] doubleValue]'
        )
    )
    height = float(
        fb.evaluateExpression(
            '(CGFloat)[(NSNumber *)['
            + layerObject
            + ' valueForKeyPath:@"bounds.size.height"] doubleValue]'
        )
    )
    if width == 0.0 or height == 0.0:
        print(
            "Nothing to see here - the size of this element is {} x {}.".format(
                width, height
            )
        )
        return

    if _isMacintoshTarget():
        image = _macintoshWindowImageForLayer(layerObject)
        if image is not None:
            _showImage(image)
            return

        result = fb.evaluateExpressionValue(
            "(id)({ NSImage *image = (NSImage *)[[NSImage alloc] initWithSize:(NSSize){"
            + str(width)
            + ", "
            + str(height)
            + "}]; [image lockFocus]; ((void (*)(id, SEL, void *))objc_msgSend)("
            + layerObject
            + ", @selector(renderInContext:), ((void *(*)(id, SEL))objc_msgSend)([NSGraphicsContext currentContext], @selector(graphicsPort))); [image unlockFocus]; image; })",
            printErrors=False,
        )
        if result.GetError() is not None and str(result.GetError()) != "success":
            print(result.GetError())
            if _expressionWasInterrupted(result):
                _printMacintoshVisualizationInterruption("layer")
        else:
            image = result.GetValue()
            _showImage(image)
    else:
        fb.evaluateEffect(
            "UIGraphicsBeginImageContextWithOptions((CGSize){"
            + str(width)
            + ", "
            + str(height)
            + "}, NO, 0.0)"
        )
        fb.evaluateEffect(
            "[" + layerObject + " renderInContext:(void *)UIGraphicsGetCurrentContext()]"
        )

        result = fb.evaluateExpressionValue(
            "(UIImage *)UIGraphicsGetImageFromCurrentImageContext()"
        )
        if result.GetError() is not None and str(result.GetError()) != "success":
            print(result.GetError())
        else:
            image = result.GetValue()
            _showImage(image)

        fb.evaluateEffect("UIGraphicsEndImageContext()")


def _showView(view):
    view = _evaluateTargetExpression(view)
    if view is None:
        return

    viewObject = "((id)(void *){})".format(view)

    if _isMacintoshTarget():
        size = "((NSRect)[(NSView *)" + viewObject + " bounds]).size"
        width = float(fb.evaluateExpression("(CGFloat)(" + size + ".width)"))
        height = float(fb.evaluateExpression("(CGFloat)(" + size + ".height)"))
        if width == 0.0 or height == 0.0:
            print(
                "Nothing to see here - the size of this element is {} x {}.".format(
                    width, height
                )
            )
            return

        image = _macintoshWindowImageForView(viewObject)
        if image is not None:
            _showImage(image)
            return

        result = fb.evaluateExpressionValue(
            "(id)({ NSView *chiselVisualizeView = (NSView *)"
            + viewObject
            + "; NSWindow *chiselVisualizeWindow = [chiselVisualizeView window]; NSImage *chiselVisualizeImage = nil; NSRect chiselVisualizeRect = (NSRect){{0.0, 0.0}, {"
            + str(width)
            + ", "
            + str(height)
            + "}}; if (chiselVisualizeWindow != nil) { CGFloat chiselVisualizeScale = (CGFloat)[chiselVisualizeWindow backingScaleFactor]; NSRect chiselVisualizeBackingRect = (NSRect){{0.0, 0.0}, {"
            + str(width)
            + " * chiselVisualizeScale, "
            + str(height)
            + ' * chiselVisualizeScale}}; NSBitmapImageRep *chiselVisualizeImageRep = ((NSBitmapImageRep *(*)(id, SEL, NSRect, NSRect, NSColorSpace *))objc_msgSend)(chiselVisualizeView, @selector(_bitmapImageRepForCachingDisplayInRect:toRect:colorSpace:), chiselVisualizeRect, chiselVisualizeBackingRect, [chiselVisualizeWindow colorSpace]); if (chiselVisualizeImageRep != nil) { ((void (*)(id, SEL, NSRect, NSBitmapImageRep *))objc_msgSend)(chiselVisualizeView, @selector(cacheDisplayInRect:toBitmapImageRep:), chiselVisualizeRect, chiselVisualizeImageRep); chiselVisualizeImage = (NSImage *)[[NSImage alloc] initWithSize:[chiselVisualizeImageRep size]]; [chiselVisualizeImage addRepresentation:chiselVisualizeImageRep]; } } chiselVisualizeImage; })',
            printErrors=False,
        )
        if result.GetError() is not None and str(result.GetError()) != "success":
            print(result.GetError())
            if _expressionWasInterrupted(result):
                _printMacintoshVisualizationInterruption("view")
        else:
            image = result.GetValue()
            _showImage(image)
    else:
        _showLayer("[" + viewObject + " layer]")


def _showPixelBuffer(target):
    imgVar = "$imageOut" + str(round(time.time()))
    fb.evaluateExpression("CGImageRef " + imgVar + " = NULL")
    fb.evaluateExpression(
        "(OSStatus)VTCreateCGImageFromCVPixelBuffer((CVPixelBufferRef)"
        + target
        + ", NULL, &"
        + imgVar
        + ")"
    )
    image = fb.evaluateExpression("[UIImage imageWithCGImage:" + imgVar + "]")
    _showImage(image)
    fb.evaluateExpression("CGImageRelease(" + imgVar + ")")


def _dataIsImage(data):
    data = "(" + data + ")"

    result = fb.evaluateExpressionValue("(id)[UIImage imageWithData:" + data + "]")

    if result.GetError() is not None and str(result.GetError()) != "success":
        return False
    else:
        isImage = result.GetValueAsUnsigned() != 0
        return isImage


def _dataIsString(data):
    data = "(" + data + ")"

    result = fb.evaluateExpressionValue(
        "(NSString*)[[NSString alloc] initWithData:" + data + " encoding:4]"
    )

    if result.GetError() is not None and str(result.GetError()) != "success":
        return False
    else:
        isString = result.GetValueAsUnsigned() != 0
        return isString


def _visualize(target):
    target = _evaluateTargetExpression(target)
    if target is None:
        return

    if _isCGImage(target):
        _showImage(_imageCommandForCGImage(target))
    elif _evaluateBooleanExpression(
        "(unsigned long)CFGetTypeID((CFTypeRef){}) == (unsigned long)CVPixelBufferGetTypeID()".format(
            target
        )
    ):
        _showPixelBuffer(target)
    else:
        if objectHelpers.isKindOfClass(target, "UIImage") or objectHelpers.isKindOfClass(
            target, "NSImage"
        ):
            _showImage(target)
        elif objectHelpers.isKindOfClass(target, "NSView"):
            _showView(target)
        elif objectHelpers.isKindOfClass(target, "UIView"):
            _showView(target)
        elif objectHelpers.isKindOfClass(target, "CALayer"):
            _showLayer(target)
        elif (
            objectHelpers.isKindOfClass(target, "UIColor")
            or objectHelpers.isKindOfClass(target, "CIColor")
            or _colorIsCGColorRef(target)
        ):
            _showColor(target)
        elif objectHelpers.isKindOfClass(target, "NSData"):
            if _dataIsImage(target):
                _showImage("(id)[UIImage imageWithData:" + target + "]")
            elif _dataIsString(target):
                print(
                    fb.describeObject(
                        "[[NSString alloc] initWithData:" + target + " encoding:4]"
                    )
                )
            else:
                print("Data isn't an image and isn't a string.")
        elif objectHelpers.isKindOfClass(target, "CIImage"):
            if _isMacintoshTarget():
                _showImage(
                    "(id)({ NSCIImageRep *chiselVisualizeImageRep = [NSCIImageRep imageRepWithCIImage:(CIImage *)"
                    + target
                    + "]; NSImage *chiselVisualizeImage = [[NSImage alloc] initWithSize:[chiselVisualizeImageRep size]]; [chiselVisualizeImage addRepresentation:chiselVisualizeImageRep]; chiselVisualizeImage; })"
                )
            else:
                _showImage("[UIImage imageWithCIImage:(id)" + target + "]")
        else:
            print(
                "{} isn't supported. You can visualize UIImage, NSImage, CGImageRef, UIView, NSView, CALayer, NSData, UIColor, CIColor, CIImage, CGColorRef or CVPixelBuffer.".format(
                    objectHelpers.className(target)
                )
            )


class FBVisualizeCommand(fb.FBCommand):
    def name(self):
        return "visualize"

    def description(self):
        return "Open a UIImage, NSImage, CGImageRef, UIView, NSView, CALayer, NSData, UIColor, CIColor, CIImage, CGColorRef or CVPixelBuffer in Preview.app on your Mac."

    def args(self):
        return [
            fb.FBCommandArgument(
                arg="target", type="(id)", help="The object to visualize."
            )
        ]

    def run(self, arguments, options):
        _visualize(arguments[0])
