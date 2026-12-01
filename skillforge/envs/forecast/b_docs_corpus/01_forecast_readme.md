# Demand forecasting environment: README

This environment asks for a daily demand forecast for a set of products sold in several stores. A policy is a Python class that receives the history as numpy arrays and returns one array with the forecast for the next four weeks.

## Data layout

All arrays are indexed by product, store and day. Day 0 is the first day of the history. The history covers two years of daily data and the forecast covers the 28 days that follow.

The policy receives the units sold per day, the selling price, a promotion indicator, a store calendar, the units delivered to the store, a product category and two calendar arrays: the day of the week and the day of the year. Prices, promotions and the store calendar extend over the forecast days. The other arrays cover the history only.

## What a forecast is

The forecast is a non-negative number for each product, store and day. It is compared with what actually happened, using the weighted absolute percentage error: the sum of the absolute errors divided by the sum of the actual values. A forecast is useful only if it is better than a simple baseline, so the error is reported relative to a seasonal-naive forecast and to a strong reference model.

## Running a policy

The policy runs in a restricted process with a time limit and a memory limit. It may import numpy and a few modules of the standard library. It cannot read files or use the network. A policy that raises an exception or returns an array of the wrong shape is invalid.

## Practical notes on numpy

Operations on whole arrays are much faster than Python loops over single elements. Functions such as `numpy.nanmean` ignore missing values, and boolean masks select the elements that satisfy a condition. Broadcasting lets an array of shape (products, 1) combine with an array of shape (1, days) without copying data.
