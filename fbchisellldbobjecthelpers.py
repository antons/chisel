#!/usr/bin/python

# Copyright (c) Facebook, Inc. and its affiliates. All Rights Reserved
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

import fbchisellldbbase as fb


def isKindOfClass(obj, className):
    if obj is None:
        return False
    isKindOfClassStr = '({{ Class targetClass = (Class)object_getClass((id){}); Class queryClass = (Class)objc_getClass("{}"); BOOL isKindOfClass = NO; while (targetClass != (Class)0) {{ if (targetClass == queryClass) {{ isKindOfClass = YES; break; }} targetClass = (Class)class_getSuperclass(targetClass); }} isKindOfClass; }})'
    return fb.evaluateBooleanExpression(isKindOfClassStr.format(obj, className))


def className(obj):
    return fb.evaluateExpressionValue(
        "(id)[(" + obj + ") class]"
    ).GetObjectDescription()
